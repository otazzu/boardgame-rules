"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import CitationBadge from "@/components/CitationBadge";
import { fetchCurrentConversation, streamChat } from "@/lib/api";
import type { ActiveCitation, ChatMessage, Citation } from "@/types/api";
import {
  CHAT_ERROR_MESSAGE,
  CHAT_RATE_LIMITED_MESSAGE,
  MESSAGE_MAX_LENGTH,
} from "@/types/api";

/**
 * Rules chat panel: loads the session history, streams assistant
 * answers via SSE and renders citations as clickable badges.
 * Text is rendered as plain text (no HTML injection, no remote
 * images, no external links).
 */
export default function ChatPane({
  gameId,
  activeCitation,
  onCitationSelect,
}: {
  gameId: string;
  activeCitation: ActiveCitation | null;
  onCitationSelect: (citation: Citation) => void;
}) {
  /** null = history still loading. */
  const [messages, setMessages] = useState<ChatMessage[] | null>(null);
  const [historyError, setHistoryError] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  /** Text of the last failed send, kept so Retry needs no retyping. */
  const [failedText, setFailedText] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchCurrentConversation(gameId, controller.signal)
      .then((data) => {
        setConversationId(data.conversation_id);
        setMessages(data.messages ?? []);
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setHistoryError(true);
        setMessages([]);
      });
    return () => controller.abort();
  }, [gameId]);

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight });
  }, [messages]);

  /**
   * Order citations by rulebook page (left to right) and, within a page,
   * by the paragraph's top-to-bottom reading order, keeping the backend's
   * original index as tie-breaker.
   */
  function byPageOrder(a: Citation, b: Citation): number {
    const order = (c: Citation) => c.order ?? c.index ?? 0;
    return a.page - b.page || order(a) - order(b);
  }

/** Mutate the last assistant message (streaming target). */
  const updateLastAssistant = useCallback(
    (fn: (msg: ChatMessage) => ChatMessage) => {
      setMessages((prev) => {
        if (!prev || prev.length === 0) return prev;
        const last = prev[prev.length - 1];
        if (last.role !== "assistant") return prev;
        const copy = [...prev];
        copy[copy.length - 1] = fn(last);
        return copy;
      });
    },
    [],
  );

  const overLimit = input.length > MESSAGE_MAX_LENGTH;
  const canSend =
    input.trim().length > 0 && !overLimit && !streaming && !historyError;

  /** Drop the optimistic user/assistant pair so a retry never duplicates it. */
  function discardOptimisticTurn() {
    setMessages((prev) => {
      if (!prev) return prev;
      const last = prev[prev.length - 1];
      const previous = prev[prev.length - 2];
      if (last?.role === "assistant" && previous?.role === "user") {
        return prev.slice(0, -2);
      }
      return prev;
    });
  }

  function failSend(text: string) {
    setSendError("No se pudo contactar con la API. Inténtalo de nuevo.");
    setFailedText(text);
    discardOptimisticTurn();
  }

  async function sendText(text: string) {
    if (streaming) return;
    setInput("");
    setSendError(null);
    setFailedText(null);
    setStreaming(true);
    setMessages((prev) => [
      ...(prev ?? []),
      { role: "user", text },
      { role: "assistant", text: "", citations: [], streaming: true },
    ]);

    let failed = false;
    try {
      await streamChat(
        { game_id: gameId, conversation_id: conversationId, message: text },
        (event) => {
          switch (event.type) {
            case "meta":
              setConversationId(event.conversation_id);
              break;
            case "delta":
              updateLastAssistant((m) => ({ ...m, text: m.text + event.text }));
              break;
            case "citation":
              updateLastAssistant((m) => ({
                ...m,
                citations: [
                  ...(m.citations ?? []),
                  {
                    index: event.index,
                    page: event.page,
                    cited_text: event.cited_text,
                    ...(event.order !== undefined ? { order: event.order } : {}),
                  },
                ],
              }));
              break;
            case "fallback":
              // The backend reports transient failures (provider/network
              // errors, rate limit) as a fixed fallback frame. Treat them as
              // failed sends so the user gets Retry without retyping.
              if (
                event.message === CHAT_ERROR_MESSAGE ||
                event.message === CHAT_RATE_LIMITED_MESSAGE
              ) {
                failed = true;
                break;
              }
              updateLastAssistant((m) => ({
                ...m,
                text: event.message,
                citations: [],
                fallback: true,
              }));
              break;
            case "done":
              updateLastAssistant((m) => ({ ...m, streaming: false }));
              break;
          }
        },
      );
      if (failed) {
        failSend(text);
      } else {
        // Consolidate even if the stream ended without a `done` event.
        updateLastAssistant((m) => ({ ...m, streaming: false }));
      }
    } catch {
      failSend(text);
    } finally {
      setStreaming(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!canSend) return;
    await sendText(text);
  }

  function handleRetry() {
    if (!failedText || streaming || historyError) return;
    void sendText(failedText);
  }

  return (
    <div className="flex h-full min-h-0 flex-col bg-background-alt">
      <div className="flex items-center justify-between border-b border-white/5 px-4 py-2.5">
        <h2 className="text-xs font-semibold tracking-widest text-muted uppercase">
          Chat de reglas
        </h2>
        {streaming && (
          <span className="flex items-center gap-1.5 text-xs text-accent">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
            Respondiendo…
          </span>
        )}
      </div>

      {historyError && (
        <p className="border-b border-white/5 bg-surface px-4 py-2 text-xs text-muted">
          No se pudo cargar el historial de la conversación.
        </p>
      )}

      <div ref={listRef} className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
        {messages === null && (
          <div className="space-y-4" aria-hidden="true">
            {Array.from({ length: 3 }, (_, i) => (
              <div
                key={i}
                className="h-16 w-2/3 animate-pulse rounded-lg bg-surface"
              />
            ))}
          </div>
        )}

        {messages !== null && messages.length === 0 && !historyError && (
          <div className="flex h-full items-center justify-center">
            <p className="max-w-xs text-center text-xs text-muted">
              Pregunta lo que necesites sobre el reglamento. Las respuestas
              incluyen citas con la página exacta.
            </p>
          </div>
        )}

        {messages?.map((msg, i) => (
          <div
            key={msg.id ?? i}
            className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}
          >
            <div
              className={`max-w-[85%] rounded-lg px-3.5 py-2.5 text-sm leading-relaxed ${
                msg.role === "user"
                  ? "rounded-br-sm bg-accent/15 text-white"
                  : msg.fallback
                    ? "rounded-bl-sm border border-white/10 bg-surface text-muted italic"
                    : "rounded-bl-sm bg-surface text-white"
              }`}
            >
              <p className="whitespace-pre-wrap break-words">
                {msg.text}
                {msg.streaming && (
                  <span className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-accent align-text-bottom" />
                )}
              </p>
            </div>

            {msg.role === "assistant" &&
              !msg.streaming &&
              (msg.citations?.length ?? 0) > 0 && (
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {msg
                    .citations!.map((c, ci) => ({ c, ci }))
                    .sort((x, y) => byPageOrder(x.c, y.c))
                    .map(({ c, ci }) => (
                      <CitationBadge
                        key={`${c.page}-${ci}`}
                        citation={c}
                        active={
                          activeCitation?.page === c.page &&
                          activeCitation.citedText === c.cited_text
                        }
                        onClick={() => onCitationSelect(c)}
                      />
                    ))}
                </div>
              )}
          </div>
        ))}
      </div>

      <form onSubmit={handleSubmit} className="border-t border-white/5 p-3">
        {sendError && (
          <div className="mb-2 flex items-center justify-between gap-2 rounded-lg border border-accent/40 bg-accent/10 px-3 py-2">
            <p className="text-xs text-accent">{sendError}</p>
            {failedText && (
              <button
                type="button"
                onClick={handleRetry}
                disabled={streaming || historyError}
                className="shrink-0 rounded-md border border-accent px-3 py-1 text-xs font-semibold text-accent transition-colors hover:bg-accent hover:text-black disabled:cursor-not-allowed disabled:opacity-50"
              >
                Reintentar
              </button>
            )}
          </div>
        )}
        <div className="flex items-end gap-2">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                if (canSend) void handleSubmit(e);
              }
            }}
            rows={2}
            placeholder="Escribe tu duda sobre las reglas…"
            aria-label="Mensaje"
            className="min-h-[44px] flex-1 resize-none rounded-lg border border-white/10 bg-surface px-3 py-2.5 text-sm text-white placeholder:text-muted focus:border-accent focus:ring-1 focus:ring-accent focus:outline-none"
          />
          <button
            type="submit"
            disabled={!canSend}
            className="h-11 rounded-lg bg-accent px-4 text-sm font-semibold text-black transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Enviar
          </button>
        </div>
        <div className="mt-1.5 text-right">
          <span
            className={`text-xs ${overLimit ? "font-semibold text-accent" : "text-muted"}`}
          >
            {input.length}/{MESSAGE_MAX_LENGTH}
          </span>
        </div>
      </form>
    </div>
  );
}
