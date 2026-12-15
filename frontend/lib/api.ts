import type {
  ChatRequest,
  ChatSSEEvent,
  CurrentConversation,
  Game,
} from "@/types/api";

/** Base URL of the FastAPI backend. */
export const API_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const SESSION_KEY = "boardgame-rules:session-id";

/**
 * Return the anonymous session id, generating and persisting a UUID
 * in localStorage on first use. Browser-only: returns "" during SSR.
 */
export function getSessionId(): string {
  if (typeof window === "undefined") return "";
  let id = window.localStorage.getItem(SESSION_KEY);
  if (!id) {
    id = crypto.randomUUID();
    window.localStorage.setItem(SESSION_KEY, id);
  }
  return id;
}

/** fetch() with the X-Session-ID header attached to every request. */
export async function apiFetch(
  path: string,
  init?: RequestInit,
): Promise<Response> {
  return fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      "X-Session-ID": getSessionId(),
      ...(init?.headers ?? {}),
    },
  });
}

export function coverUrl(gameId: string): string {
  return `${API_URL}/api/games/${encodeURIComponent(gameId)}/cover`;
}

export function pdfUrl(gameId: string): string {
  return `${API_URL}/api/games/${encodeURIComponent(gameId)}/pdf`;
}

export async function fetchGames(signal?: AbortSignal): Promise<Game[]> {
  const res = await apiFetch("/api/games", { signal });
  if (!res.ok) throw new Error(`GET /api/games failed: ${res.status}`);
  const data: unknown = await res.json();
  // Tolerate both a bare array and an { items: [...] } envelope.
  const list = Array.isArray(data)
    ? data
    : Array.isArray((data as { items?: unknown })?.items)
      ? ((data as { items: Game[] }).items)
      : [];
  return list as Game[];
}

export async function fetchCurrentConversation(
  gameId: string,
  signal?: AbortSignal,
): Promise<CurrentConversation> {
  const res = await apiFetch(
    `/api/games/${encodeURIComponent(gameId)}/conversations/current`,
    { signal },
  );
  if (!res.ok) throw new Error(`GET conversations/current failed: ${res.status}`);
  return (await res.json()) as CurrentConversation;
}

export async function resetConversation(gameId: string): Promise<void> {
  const res = await apiFetch(
    `/api/games/${encodeURIComponent(gameId)}/conversations/reset`,
    { method: "POST" },
  );
  if (!res.ok) throw new Error(`POST conversations/reset failed: ${res.status}`);
}

/**
 * Case- and accent-insensitive normalization for real-time search
 * ("insensible a mayúsculas y tildes").
 */
export function normalizeForSearch(value: string): string {
  return value
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "");
}

/**
 * Send a chat message and consume the SSE stream, invoking `onEvent`
 * for every typed event. Uses native fetch + ReadableStream.
 */
export async function streamChat(
  body: ChatRequest,
  onEvent: (event: ChatSSEEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await apiFetch("/api/chat", {
    method: "POST",
    body: JSON.stringify(body),
    headers: { Accept: "text/event-stream" },
    signal,
  });
  if (!res.ok || !res.body) {
    throw new Error(`POST /api/chat failed: ${res.status}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    // SSE frames are separated by a blank line.
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      const event = parseSSEFrame(frame);
      if (event) onEvent(event);
    }
  }

  // Flush any trailing frame without a final blank line.
  if (buffer.trim()) {
    const event = parseSSEFrame(buffer);
    if (event) onEvent(event);
  }
}

/** Parse one SSE frame (`event:` + `data:` lines) into a typed event. */
export function parseSSEFrame(frame: string): ChatSSEEvent | null {
  let eventName = "";
  const dataLines: string[] = [];
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }
  if (!eventName && dataLines.length === 0) return null;

  let data: Record<string, unknown> = {};
  if (dataLines.length > 0) {
    try {
      data = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
    } catch {
      data = { text: dataLines.join("\n") };
    }
  }

  switch (eventName) {
    case "meta":
      return {
        type: "meta",
        conversation_id: String(data.conversation_id ?? ""),
      };
    case "delta":
      return { type: "delta", text: String(data.text ?? "") };
    case "citation":
      return {
        type: "citation",
        index: Number(data.index ?? 0),
        page: Number(data.page ?? 0),
        cited_text: String(data.cited_text ?? ""),
      };
    case "fallback":
      return { type: "fallback", message: String(data.message ?? "") };
    case "done":
      return { type: "done" };
    default:
      return null;
  }
}
