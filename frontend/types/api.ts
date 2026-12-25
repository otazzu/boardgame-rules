/**
 * Shared API types for the boardgame-rules frontend.
 *
 * The backend is not implemented yet; shapes are typed tolerantly
 * (optional fields) and will be tightened when the FastAPI contract lands.
 */

/** A game listed in the catalog (GET /api/games). */
export interface Game {
  id: string;
  title: string;
  slug?: string;
  description?: string;
  /** Total rulebook pages, when known. Used for the "PDF · N págs." line. */
  page_count?: number | null;
  /** Whether the original PDF is available for the viewer. */
  has_pdf?: boolean;
}

/** A resolved citation attached to an assistant message. */
export interface Citation {
  /** Citation index within the assistant message (from the SSE event). */
  index?: number;
  /** 1-indexed rulebook page. */
  page: number;
  /** Exact quoted fragment, used for highlighting in the PDF viewer. */
  cited_text: string;
  /** Page-local reading order of the cited paragraph (top to bottom). */
  order?: number;
}

export type MessageRole = "user" | "assistant";

/** A chat message, either persisted (history) or in-memory (streaming). */
export interface ChatMessage {
  id?: string;
  role: MessageRole;
  text: string;
  citations?: Citation[];
  /** Backend status; "blocked" messages never reach the LLM context. */
  status?: string;
  /** True when the message came from a `fallback` SSE event. */
  fallback?: boolean;
  /** True while the assistant response is still streaming. */
  streaming?: boolean;
}

/** Response of GET /api/games/{game_id}/conversations/current. */
export interface CurrentConversation {
  conversation_id: string | null;
  messages: ChatMessage[];
}

/** Typed SSE events emitted by POST /api/chat. */
export type ChatSSEEvent =
  | { type: "meta"; conversation_id: string }
  | { type: "delta"; text: string }
  | { type: "citation"; index: number; page: number; cited_text: string; order?: number }
  | { type: "fallback"; message: string }
  | { type: "done" };

/** Request body of POST /api/chat. Never send history or system prompts. */
export interface ChatRequest {
  game_id: string;
  conversation_id: string | null;
  message: string;
}

/** Shared state for citation-driven PDF navigation. */
export interface ActiveCitation {
  page: number;
  citedText: string;
}

/** Strict character limit for chat messages. */
export const MESSAGE_MAX_LENGTH = 500;

/**
 * Fixed transient-failure replies from the backend (`app/security.py`).
 * Unlike the other fallbacks (not found, blocked, out of scope) these are
 * failed turns, so the UI offers Retry instead of showing them as answers.
 */
export const CHAT_ERROR_MESSAGE =
  "Se produjo un error al procesar la pregunta. Inténtalo de nuevo.";
export const CHAT_RATE_LIMITED_MESSAGE =
  "Demasiadas peticiones. Espera un momento e inténtalo de nuevo.";
