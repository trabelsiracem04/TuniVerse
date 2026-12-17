import { useCallback, useEffect, useRef, useState } from "react";
import { API_BASE_URL } from "../config/api";
import type {
  ChatMessage,
  ChatSourcePlace,
  ChatStreamEvent,
  PlaceFilters,
} from "../types";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isChatSourcePlace(value: unknown): value is ChatSourcePlace {
  if (!isRecord(value)) return false;

  return (
    typeof value.id === "number" &&
    typeof value.name === "string" &&
    typeof value.city === "string" &&
    typeof value.category === "string" &&
    (value.cover_image === undefined ||
      value.cover_image === null ||
      typeof value.cover_image === "string") &&
    typeof value.latitude === "number" &&
    typeof value.longitude === "number" &&
    typeof value.rate === "number"
  );
}

function parseChatStreamEvent(data: string): ChatStreamEvent {
  let value: unknown;
  try {
    value = JSON.parse(data);
  } catch {
    throw new Error("The chat server sent invalid event data.");
  }

  if (!isRecord(value) || typeof value.type !== "string") {
    throw new Error("The chat server sent an invalid event.");
  }

  switch (value.type) {
    case "sources":
      if (
        Array.isArray(value.places) &&
        value.places.every(isChatSourcePlace)
      ) {
        return { type: "sources", places: value.places };
      }
      break;
    case "notice":
    case "error":
      if (typeof value.message === "string") {
        return { type: value.type, message: value.message };
      }
      break;
    case "token":
      if (typeof value.content === "string") {
        return { type: "token", content: value.content };
      }
      break;
    case "cited":
      if (
        Array.isArray(value.ids) &&
        value.ids.every((id) => typeof id === "number")
      ) {
        return { type: "cited", ids: value.ids };
      }
      break;
    case "done":
      if (typeof value.conversation_id === "number") {
        return { type: "done", conversation_id: value.conversation_id };
      }
      break;
  }

  throw new Error(`The chat server sent an invalid "${value.type}" event.`);
}

async function* readSseData(
  reader: ReadableStreamDefaultReader<Uint8Array>
): AsyncGenerator<string> {
  const decoder = new TextDecoder();
  let buffer = "";
  let dataLines: string[] = [];

  const consumeLine = (line: string): string | undefined => {
    if (line === "") {
      if (dataLines.length === 0) return undefined;
      const data = dataLines.join("\n");
      dataLines = [];
      return data;
    }

    if (line.startsWith(":")) return undefined;
    const separator = line.indexOf(":");
    const field = separator < 0 ? line : line.slice(0, separator);
    if (field !== "data") return undefined;

    let value = separator < 0 ? "" : line.slice(separator + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    dataLines.push(value);
    return undefined;
  };

  while (true) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });

    let newlineIndex = buffer.indexOf("\n");
    while (newlineIndex >= 0) {
      let line = buffer.slice(0, newlineIndex);
      buffer = buffer.slice(newlineIndex + 1);
      if (line.endsWith("\r")) line = line.slice(0, -1);

      const data = consumeLine(line);
      if (data !== undefined) yield data;
      newlineIndex = buffer.indexOf("\n");
    }

    if (done) break;
  }

  if (buffer.length > 0) {
    const line = buffer.endsWith("\r") ? buffer.slice(0, -1) : buffer;
    const data = consumeLine(line);
    if (data !== undefined) yield data;
  }

  if (dataLines.length > 0) yield dataLines.join("\n");
}

function createMessageId(): string {
  return crypto.randomUUID();
}

async function getResponseError(response: Response): Promise<Error> {
  const body = await response.text();
  if (body) {
    try {
      const payload: unknown = JSON.parse(body);
      if (
        isRecord(payload) &&
        typeof payload.detail === "string"
      ) {
        return new Error(payload.detail);
      }
    } catch {
      return new Error(body);
    }
    return new Error(body);
  }

  return new Error(`Chat request failed (${response.status}).`);
}

export const CHAT_STORAGE_KEY = "tuniverse.chat.v1";

interface StoredChat {
  messages: ChatMessage[];
  conversationId: number | null;
  highlightedPlaces: ChatSourcePlace[];
}

const EMPTY_CHAT: StoredChat = {
  messages: [],
  conversationId: null,
  highlightedPlaces: [],
};

function isStoredMessage(value: unknown): value is ChatMessage {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    (value.role === "user" || value.role === "assistant") &&
    typeof value.content === "string"
  );
}

function loadStoredChat(): StoredChat {
  try {
    const raw = window.sessionStorage.getItem(CHAT_STORAGE_KEY);
    if (!raw) return EMPTY_CHAT;
    const value: unknown = JSON.parse(raw);
    if (!isRecord(value)) return EMPTY_CHAT;

    const messages = Array.isArray(value.messages)
      ? value.messages
          .filter(isStoredMessage)
          .map((message) => ({ ...message, isStreaming: false }))
      : [];
    const conversationId =
      typeof value.conversationId === "number" ? value.conversationId : null;
    const highlightedPlaces = Array.isArray(value.highlightedPlaces)
      ? value.highlightedPlaces.filter(isChatSourcePlace)
      : [];

    return { messages, conversationId, highlightedPlaces };
  } catch {
    return EMPTY_CHAT;
  }
}

function saveStoredChat(chat: StoredChat): void {
  try {
    if (chat.messages.length === 0 && chat.conversationId === null) {
      window.sessionStorage.removeItem(CHAT_STORAGE_KEY);
    } else {
      window.sessionStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(chat));
    }
  } catch {
    // Storage full or unavailable: the chat still works, it just won't
    // survive a page reload.
  }
}

export function useStreamingChat() {
  const [initialChat] = useState(loadStoredChat);
  const [messages, setMessages] = useState<ChatMessage[]>(initialChat.messages);
  const [isStreaming, setIsStreaming] = useState(false);
  const [conversationId, setConversationId] = useState<number | null>(
    initialChat.conversationId
  );
  const [highlightedPlaces, setHighlightedPlaces] = useState<ChatSourcePlace[]>(
    initialChat.highlightedPlaces
  );
  const [error, setError] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const requestIdRef = useRef(0);

  const sendMessage = useCallback(
    async (text: string, activeFilters?: Partial<PlaceFilters>) => {
      const message = text.trim();
      if (!message || controllerRef.current) return;

      const controller = new AbortController();
      const requestId = ++requestIdRef.current;
      const userMessageId = createMessageId();
      const assistantMessageId = createMessageId();
      controllerRef.current = controller;
      setIsStreaming(true);
      setError(null);
      setHighlightedPlaces([]);
      setMessages((current) => [
        ...current,
        { id: userMessageId, role: "user", content: message },
        {
          id: assistantMessageId,
          role: "assistant",
          content: "",
          isStreaming: true,
        },
      ]);

      const updateAssistantMessage = (
        update: (current: ChatMessage) => ChatMessage
      ) => {
        setMessages((current) =>
          current.map((item) =>
            item.id === assistantMessageId ? update(item) : item
          )
        );
      };

      let sourcePlaces: ChatSourcePlace[] = [];
      let receivedDone = false;
      let receivedError = false;

      try {
        const response = await fetch(`${API_BASE_URL}/chat/stream`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message,
            conversation_id: conversationId,
            category: activeFilters?.category || undefined,
            city: activeFilters?.city || undefined,
          }),
          signal: controller.signal,
        });

        if (!response.ok) throw await getResponseError(response);
        if (!response.body) {
          throw new Error("The chat server returned an empty response.");
        }

        const reader = response.body.getReader();
        try {
          for await (const data of readSseData(reader)) {
            if (requestIdRef.current !== requestId) break;
            const event = parseChatStreamEvent(data);

            switch (event.type) {
              case "sources":
                // Keep the places hidden while the model is still writing: the cards
                // and map pins appear with the "cited" event, once the answer is done.
                sourcePlaces = event.places;
                break;
              case "notice":
                updateAssistantMessage((item) => ({
                  ...item,
                  notices: [...(item.notices ?? []), event.message],
                }));
                break;
              case "token":
                updateAssistantMessage((item) => ({
                  ...item,
                  content: item.content + event.content,
                }));
                break;
              case "cited": {
                const citedPlaces = sourcePlaces.filter((place) =>
                  event.ids.includes(place.id)
                );
                updateAssistantMessage((item) => ({
                  ...item,
                  sources: citedPlaces,
                  citedPlaceIds: event.ids,
                }));
                setHighlightedPlaces(citedPlaces);
                break;
              }
              case "done":
                receivedDone = true;
                setConversationId(event.conversation_id);
                break;
              case "error":
                receivedError = true;
                setError(event.message);
                break;
            }

            if (receivedDone || receivedError) break;
          }
        } finally {
          reader.releaseLock();
        }

        if (
          !receivedDone &&
          !receivedError &&
          requestIdRef.current === requestId
        ) {
          setError("The chat stream ended before the response was complete.");
        }
      } catch (caught) {
        if (
          requestIdRef.current === requestId &&
          !controller.signal.aborted
        ) {
          controller.abort();
          setError(
            caught instanceof Error
              ? caught.message
              : "Unable to send your message."
          );
        }
      } finally {
        if (controllerRef.current === controller) {
          controllerRef.current = null;
        }
        if (requestIdRef.current === requestId) {
          setIsStreaming(false);
          updateAssistantMessage((item) => ({ ...item, isStreaming: false }));
        }
      }
    },
    [conversationId]
  );

  const stopStreaming = useCallback(() => {
    const controller = controllerRef.current;
    if (!controller) return;

    controller.abort();
    controllerRef.current = null;
    requestIdRef.current += 1;
    setIsStreaming(false);
    setMessages((current) =>
      current.map((item) =>
        item.isStreaming ? { ...item, isStreaming: false } : item
      )
    );
  }, []);

  const clearChat = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    requestIdRef.current += 1;
    setMessages([]);
    setIsStreaming(false);
    setConversationId(null);
    setHighlightedPlaces([]);
    setError(null);
  }, []);

  // Save once an answer is complete (not on every streamed token).
  useEffect(() => {
    if (isStreaming) return;
    saveStoredChat({ messages, conversationId, highlightedPlaces });
  }, [messages, conversationId, highlightedPlaces, isStreaming]);

  useEffect(
    () => () => {
      controllerRef.current?.abort();
      requestIdRef.current += 1;
    },
    []
  );

  return {
    messages,
    isStreaming,
    conversationId,
    highlightedPlaces,
    error,
    sendMessage,
    stopStreaming,
    clearChat,
  };
}