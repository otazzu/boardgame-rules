"""Anthropic client: prefilter (structured output) + cited streaming answers.

The client is a thin seam over the official SDK. The rest of the app talks
to it through typed events so the pipeline can be unit-tested with a fake
client (no network). `claude-haiku-5-5` accepts no temperature/top_p/top_k,
so none are sent.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import anthropic

from app import config, prompts

log = logging.getLogger("app.llm")

PREFILTER_TOOL = {
    "name": "classify",
    "description": "Clasifica el mensaje del usuario y reescríbelo de forma autocontenida.",
    "input_schema": {
        "type": "object",
        "properties": {
            "decision": {
                "type": "string",
                "enum": ["en_alcance", "ambigua", "fuera_de_alcance", "manipulacion"],
            },
            "consulta_autonoma": {"type": "string"},
        },
        "required": ["decision", "consulta_autonoma"],
    },
}


@dataclass
class PrefilterResult:
    decision: str
    consulta_autonoma: str


@dataclass
class TextDelta:
    text: str


@dataclass
class CitationDelta:
    search_result_index: int
    start_block_index: int
    end_block_index: int


@dataclass
class Finish:
    stop_reason: str | None
    usage: dict
    final_citations: list[dict]
    # Diagnostics: distinguish "the model produced no text at all" (e.g. a
    # thinking block consumed max_tokens, or an empty block) from "the model
    # wrote text without citing it".
    event_types: dict = field(default_factory=dict)
    block_types: list[str] = field(default_factory=list)
    final_text_chars: int = 0


class AnthropicClient:
    """Wraps `anthropic.Anthropic`; raises RuntimeError without an API key."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        key = api_key if api_key is not None else config.ANTHROPIC_API_KEY
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not configured")
        self.model = model or config.CLAUDE_MODEL
        self.client = anthropic.Anthropic(api_key=key)

    # -- prefilter (structured output via forced tool use) -----------------

    def prefilter(
        self, message: str, history: list[dict], game_title: str = ""
    ) -> PrefilterResult:
        kwargs = {
            "model": self.model,
            "max_tokens": 512,
            "system": prompts.build_prefilter_system(game_title),
            "messages": self._prefilter_messages(message, history),
            "tools": [PREFILTER_TOOL],
            "tool_choice": {"type": "tool", "name": "classify"},
        }
        try:
            resp = self.client.messages.create(
                **kwargs, thinking={"type": "disabled"}
            )
        except anthropic.BadRequestError as exc:
            # Some models reject thinking=disabled; the call is idempotent and
            # nothing was consumed, so retry once without the parameter.
            log.warning(
                "prefilter rejected thinking=disabled (%s); retrying without it", exc
            )
            resp = self.client.messages.create(**kwargs)
        data: dict = {}
        for block in resp.content:
            if getattr(block, "type", "") == "tool_use":
                data = block.input or {}
                break
        return PrefilterResult(
            decision=data.get("decision", "fuera_de_alcance"),
            consulta_autonoma=data.get("consulta_autonoma") or message,
        )

    # -- cited streaming answer -------------------------------------------

    def answer_stream(self, system: list[dict], messages: list[dict]):
        # Thinking is disabled by default: this model reasons unless told not
        # to, and thinking tokens count against max_tokens, so a long chain of
        # thought can starve the answer (observed: max_tokens with zero text).
        # If the model rejects thinking=disabled, retry once without it — only
        # safe while nothing has been yielded yet.
        yielded = False
        try:
            for event in self._answer_stream_once(
                system, messages, disable_thinking=True
            ):
                yielded = True
                yield event
        except anthropic.BadRequestError as exc:
            if yielded:
                raise
            log.warning(
                "answer stream rejected thinking=disabled (%s); retrying without it",
                exc,
            )
            yield from self._answer_stream_once(
                system, messages, disable_thinking=False
            )

    def _answer_stream_once(
        self, system: list[dict], messages: list[dict], *, disable_thinking: bool
    ):
        event_types: dict[str, int] = {}
        block_types: list[str] = []
        extra = {"thinking": {"type": "disabled"}} if disable_thinking else {}
        with self.client.messages.stream(
            model=self.model,
            max_tokens=config.ANSWER_MAX_TOKENS,
            system=system,
            messages=messages,
            **extra,
        ) as stream:
            for event in stream:
                event_type = getattr(event, "type", "")
                event_types[event_type] = event_types.get(event_type, 0) + 1
                if event_type == "content_block_start":
                    block_types.append(
                        getattr(event.content_block, "type", "unknown")
                    )
                if event_type == "content_block_delta":
                    delta = event.delta
                    if getattr(delta, "type", "") == "text_delta":
                        yield TextDelta(delta.text)
                    elif getattr(delta, "type", "") == "citations_delta":
                        citation = delta.citation
                        start = int(getattr(citation, "start_block_index", 0))
                        # A streamed citation may omit end_block_index; defaulting
                        # it to 0 would drop a real citation (end <= start).
                        end = int(getattr(citation, "end_block_index", start + 1))
                        yield CitationDelta(
                            search_result_index=int(
                                getattr(citation, "search_result_index", 0)
                            ),
                            start_block_index=start,
                            end_block_index=end,
                        )
            final = stream.get_final_message()

        usage = final.usage or {}
        log.info(
            "llm usage: input=%s cache_creation=%s cache_read=%s output=%s",
            getattr(usage, "input_tokens", None),
            getattr(usage, "cache_creation_input_tokens", None),
            getattr(usage, "cache_read_input_tokens", None),
            getattr(usage, "output_tokens", None),
        )
        yield Finish(
            stop_reason=final.stop_reason,
            usage={
                "input_tokens": getattr(usage, "input_tokens", 0),
                "cache_creation_input_tokens": getattr(
                    usage, "cache_creation_input_tokens", 0
                ),
                "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", 0),
                "output_tokens": getattr(usage, "output_tokens", 0),
            },
            final_citations=self._extract_citations(final),
            event_types=event_types,
            block_types=block_types,
            final_text_chars=sum(
                len(getattr(block, "text", "") or "")
                for block in (final.content or [])
                if getattr(block, "type", "") == "text"
            ),
        )

    # -- helpers ----------------------------------------------------------

    @staticmethod
    def _prefilter_messages(message: str, history: list[dict]) -> list[dict]:
        messages = [{"role": m["role"], "content": m["text"]} for m in history]
        messages.append({"role": "user", "content": message})
        return messages

    @staticmethod
    def _extract_citations(message) -> list[dict]:
        out: list[dict] = []
        for block in message.content:
            for citation in getattr(block, "citations", None) or []:
                if getattr(citation, "type", "") == "search_result_location":
                    start = int(getattr(citation, "start_block_index", 0))
                    out.append(
                        {
                            "search_result_index": getattr(
                                citation, "search_result_index", 0
                            ),
                            "start_block_index": start,
                            "end_block_index": int(
                                getattr(citation, "end_block_index", start + 1)
                            ),
                        }
                    )
        return out
