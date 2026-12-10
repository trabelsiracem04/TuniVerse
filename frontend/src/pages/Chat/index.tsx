import { Link, useLocation, useNavigate } from "react-router-dom";
import { ArrowLeft, MapPin, Sparkles } from "lucide-react";
import { ChatConversation } from "../../components/AIChatPanel";
import { useStreamingChat } from "../../hooks/useStreamingChat";
import type { ChatSourcePlace } from "../../types";

export default function ChatPage() {
  const chat = useStreamingChat();
  const navigate = useNavigate();
  const location = useLocation();

  const openPlace = (place: ChatSourcePlace) => {
    navigate(`/place/${place.id}`, {
      state: { from: location.pathname + location.search },
    });
  };

  return (
    <div className="flex h-screen flex-col bg-slate-100">
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 sm:px-8">
        <Link
          to="/explore"
          className="inline-flex items-center gap-2 text-sm font-medium text-slate-600 hover:text-primary"
        >
          <ArrowLeft size={17} />
          Explore
        </Link>
        <div className="flex items-center gap-2 font-semibold text-slate-900">
          <Sparkles size={18} className="text-primary" />
          TuniVerse AI
        </div>
        <span className="w-16" aria-hidden="true" />
      </header>

      <main className="mx-auto flex min-h-0 w-full max-w-6xl flex-1 gap-5 p-3 sm:p-6">
        <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          <ChatConversation chat={chat} onSelectPlace={openPlace} />
        </section>

        <aside className="hidden w-80 shrink-0 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm md:flex">
          <div className="border-b border-slate-200 px-4 py-3">
            <h1 className="font-semibold text-slate-900">Recommended places</h1>
            <p className="mt-1 text-xs text-slate-500">
              Places cited in your latest answer
            </p>
          </div>
          <div className="flex-1 space-y-2 overflow-y-auto p-3">
            {chat.highlightedPlaces.length === 0 ? (
              <p className="px-2 py-4 text-sm text-slate-500">
                Ask a question to see recommended places here.
              </p>
            ) : (
              chat.highlightedPlaces.map((place) => (
                <button
                  key={place.id}
                  type="button"
                  onClick={() => openPlace(place)}
                  className="flex w-full items-center gap-3 rounded-xl border border-slate-200 p-2 text-left transition hover:border-primary/40 hover:bg-primary/5"
                >
                  {place.cover_image ? (
                    <img
                      src={place.cover_image}
                      alt=""
                      className="h-14 w-14 shrink-0 rounded-lg object-cover"
                    />
                  ) : (
                    <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
                      <MapPin size={20} />
                    </span>
                  )}
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-semibold text-slate-800">
                      {place.name}
                    </span>
                    <span className="block truncate text-xs text-slate-500">
                      {place.city} · {place.category}
                    </span>
                  </span>
                </button>
              ))
            )}
          </div>
        </aside>
      </main>
    </div>
  );
}