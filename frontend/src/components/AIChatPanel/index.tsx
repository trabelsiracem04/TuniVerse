import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { MapPin, Send, Sparkles, Square, X } from "lucide-react";
import type { ChatSourcePlace, PlaceFilters } from "../../types";
import type { useStreamingChat } from "../../hooks/useStreamingChat";
import ChatMarkdown from "./ChatMarkdown";

type ChatState = ReturnType<typeof useStreamingChat>;

interface ChatConversationProps {
  chat: ChatState;
  filters?: Partial<PlaceFilters>;
  onHoverPlace?: (id: number | null) => void;
  onSelectPlace?: (place: ChatSourcePlace) => void;
}

interface AIChatPanelProps extends ChatConversationProps {
  open: boolean;
  onToggle: () => void;
}

const STARTER_PROMPTS = [
  "Best beaches near Sousse?",
  "Top Roman historical sites in Tunisia",
  "Free cultural spots in Tunis Medina",
  "Quiet mountain nature parks in the North West",
];

export function ChatConversation({
  chat,
  filters,
  onHoverPlace,
  onSelectPlace,
}: ChatConversationProps) {
  const [draft, setDraft] = useState("");
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [chat.messages, chat.error]);

  const submit = (text: string) => {
    const message = text.trim();
    if (!message || chat.isStreaming) return;
    setDraft("");
    void chat.sendMessage(message, filters);
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    submit(draft);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit(draft);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-slate-50">
      <div className="flex-1 space-y-4 overflow-y-auto p-4" aria-live="polite">
        {chat.messages.length === 0 ? (
          <div className="flex min-h-full flex-col justify-center">
            <div className="mb-5 text-center">
              <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary">
                <Sparkles size={23} />
              </div>
              <h2 className="text-lg font-semibold text-slate-900">
                Your Tunisia travel assistant
              </h2>
              <p className="mt-1 text-sm text-slate-500">
                Ask for places, ideas, or recommendations around Tunisia.
              </p>
            </div>
            <div className="grid gap-2">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => submit(prompt)}
                  disabled={chat.isStreaming}
                  className="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-left text-sm text-slate-700 transition hover:border-primary/40 hover:bg-primary/5 disabled:opacity-50"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          chat.messages.map((message) => {
            const sources = message.sources?.filter(
              (place) =>
                !message.citedPlaceIds ||
                message.citedPlaceIds.includes(place.id)
            );

            return (
              <div
                key={message.id}
                className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}
              >
                <div
                  className={`max-w-[92%] rounded-2xl px-3.5 py-3 text-sm shadow-sm ${
                    message.role === "user"
                      ? "rounded-br-md bg-[#1a7f5a] text-white"
                      : "rounded-bl-md border border-slate-200 bg-white text-slate-800"
                  }`}
                >
                  {message.content ? (
                    message.role === "assistant" ? (
                      <ChatMarkdown content={message.content} />
                    ) : (
                      <p className="whitespace-pre-wrap leading-relaxed">{message.content}</p>
                    )
                  ) : message.isStreaming ? (
                    <span className="inline-flex items-center gap-2 text-slate-500">
                      <span className="h-2 w-2 animate-pulse rounded-full bg-primary" />
                      Thinking…
                    </span>
                  ) : null}

                  {message.notices?.map((notice, index) => (
                    <p
                      key={`${message.id}-notice-${index}`}
                      className="mt-2 rounded-lg bg-amber-50 px-2.5 py-2 text-xs text-amber-800"
                    >
                      {notice}
                    </p>
                  ))}

                  {sources && sources.length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {sources.map((place) => (
                        <button
                          key={place.id}
                          type="button"
                          onMouseEnter={() => onHoverPlace?.(place.id)}
                          onMouseLeave={() => onHoverPlace?.(null)}
                          onClick={() => onSelectPlace?.(place)}
                          className="flex max-w-full items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 p-1.5 text-left transition hover:border-amber-400 hover:bg-amber-50"
                        >
                          {place.cover_image ? (
                            <img
                              src={place.cover_image}
                              alt=""
                              className="h-9 w-9 shrink-0 rounded-lg object-cover"
                              onError={(event) => {
                                event.currentTarget.style.display = "none";
                              }}
                            />
                          ) : (
                            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-white text-amber-600">
                              <MapPin size={16} />
                            </span>
                          )}
                          <span className="min-w-0">
                            <span className="block truncate text-xs font-semibold text-slate-800">
                              {place.name}
                            </span>
                            <span className="block truncate text-[11px] text-slate-500">
                              {place.city}
                            </span>
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
                  {message.isStreaming && message.content && (
                    <span className="ml-1 inline-block h-4 w-1 animate-pulse bg-primary align-middle" />
                  )}
                </div>
              </div>
            );
          })
        )}

        {chat.error && (
          <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
            {chat.error}
          </p>
        )}
        <div ref={messagesEndRef} />
      </div>

      <form onSubmit={handleSubmit} className="border-t border-slate-200 bg-white p-3">
        <div className="flex items-end gap-2 rounded-2xl border border-slate-200 bg-white p-2 focus-within:ring-2 focus-within:ring-primary/30">
          <textarea
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask about places in Tunisia…"
            rows={1}
            maxLength={1000}
            aria-label="Message the travel assistant"
            className="max-h-28 min-h-10 flex-1 resize-y bg-transparent px-2 py-2 text-sm outline-none"
          />
          {chat.isStreaming ? (
            <button
              type="button"
              onClick={chat.stopStreaming}
              aria-label="Stop response"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-slate-700 hover:bg-slate-200"
            >
              <Square size={16} />
            </button>
          ) : (
            <button
              type="submit"
              disabled={!draft.trim()}
              aria-label="Send message"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary text-white hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Send size={17} />
            </button>
          )}
        </div>
        <p className="mt-1.5 text-center text-[11px] text-slate-400">
          Answers are based on places in the TuniVerse database.
        </p>
      </form>
    </div>
  );
}

export default function AIChatPanel({
  open,
  onToggle,
  chat,
  filters,
  onHoverPlace,
  onSelectPlace,
}: AIChatPanelProps) {
  if (!open) {
    return (
      <button
        type="button"
        onClick={onToggle}
        aria-label="Open AI travel assistant"
        className="fixed bottom-5 right-5 z-[1200] flex items-center gap-2 rounded-full bg-primary px-4 py-3 text-sm font-semibold text-white shadow-xl transition hover:scale-[1.02] hover:bg-primary/90"
      >
        <Sparkles size={18} />
        Ask TuniVerse AI
      </button>
    );
  }

  return (
    <section
      aria-label="AI travel assistant"
      className="fixed inset-3 z-[1200] flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl sm:inset-y-16 sm:left-auto sm:right-5 sm:w-[390px]"
    >
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3">
        <div>
          <h2 className="font-semibold text-slate-900">TuniVerse AI</h2>
          <p className="text-xs text-slate-500">Explore Tunisia with local recommendations</p>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={chat.clearChat}
            aria-label="Start a new chat"
            title="Start a new chat"
            className="rounded-lg px-2 py-1 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-800"
          >
            New chat
          </button>
          <button
            type="button"
            onClick={onToggle}
            aria-label="Close AI travel assistant"
            className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
          >
            <X size={18} />
          </button>
        </div>
      </header>
      <ChatConversation
        chat={chat}
        filters={filters}
        onHoverPlace={onHoverPlace}
        onSelectPlace={onSelectPlace}
      />
    </section>
  );
}
