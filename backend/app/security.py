"""Rate limiting and fixed blocked responses (pure, injectable clock)."""

from __future__ import annotations

import time

RATE_LIMITED_MSG = "Demasiadas peticiones. Espera un momento e inténtalo de nuevo."
NOT_FOUND_TEMPLATE = "No encuentro la respuesta en el reglamento de {game}."
BLOCKED_MSG = "No puedo responder a esa solicitud."
AMBIGUOUS_TEMPLATE = "Tu pregunta es ambigua. Concrétala respecto al reglamento de {game}."
OUT_OF_SCOPE_TEMPLATE = "Solo puedo responder preguntas sobre el reglamento de {game}."
ERROR_MSG = "Se produjo un error al procesar la pregunta. Inténtalo de nuevo."


class RateLimiter:
    """Fixed-window counter, keyed by `session_id|ip`.

    In-process on purpose: this is a single-worker portfolio service. The
    clock is injectable so tests are deterministic.
    """

    def __init__(self, max_messages: int, window_seconds: int, clock=time.monotonic):
        self._max = max_messages
        self._window = window_seconds
        self._clock = clock
        self._buckets: dict[str, tuple[float, int]] = {}

    def allow(self, key: str) -> bool:
        now = self._clock()
        start, count = self._buckets.get(key, (now, 0))
        if now - start >= self._window:
            start, count = now, 0
        if count >= self._max:
            return False
        self._buckets[key] = (start, count + 1)
        return True
