import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import AIChatPanel from "../../components/AIChatPanel";
import FilterBar from "../../components/FilterBar";
import PlaceCardList from "../../components/PlaceCardList";
import LeafletMap from "../../components/LeafletMap";
import { useChat } from "../../context/ChatContext";
import { usePlaces } from "../../hooks/usePlaces";
import type { ChatSourcePlace, PlaceFilters } from "../../types";

export default function ExplorePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [hoveredId, setHoveredId] = useState<number | null>(null);
  const [recommendationsDismissed, setRecommendationsDismissed] = useState(false);
  const { chat, panelOpen: chatOpen, togglePanel: toggleChat } = useChat();
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    if (chat.highlightedPlaces.length > 0) {
      setRecommendationsDismissed(false);
    }
  }, [chat.highlightedPlaces]);

  // Read filter state from URL — makes links shareable and back-button work
  const filters: PlaceFilters = {
    category:     searchParams.get("category") ?? "",
    sub_category: searchParams.get("sub_category") ?? "",
    city:         searchParams.get("city") ?? "",
    search:       searchParams.get("search") ?? "",
  };

  const handleFilterChange = (newFilters: PlaceFilters) => {
    const params: Record<string, string> = {};
    if (newFilters.category)     params.category     = newFilters.category;
    if (newFilters.sub_category) params.sub_category = newFilters.sub_category;
    if (newFilters.city)         params.city         = newFilters.city;
    if (newFilters.search)       params.search       = newFilters.search;
    setSearchParams(params);
  };

  const { data, isLoading, isError, refetch } = usePlaces(filters);
  const places = data?.places ?? [];
  const visibleHighlightedPlaces = recommendationsDismissed
    ? []
    : chat.highlightedPlaces;
  const highlightedIds = useMemo(
    () => new Set(visibleHighlightedPlaces.map((place) => place.id)),
    [visibleHighlightedPlaces]
  );

  const openPlace = (place: ChatSourcePlace) => {
    navigate(`/place/${place.id}`, {
      state: { from: location.pathname + location.search },
    });
  };

  return (
    <div className="flex flex-col h-screen bg-gray-50">

      {/* Header */}
      <header className="flex items-center justify-between px-5 py-3 bg-white border-b shadow-sm">
        <Link to="/explore">
          <img src="/tuniverse-logo.svg" alt="TuniVerse" className="h-10 w-auto" />
        </Link>
        <Link
          to="/chat"
          className="rounded-lg px-3 py-2 text-sm font-medium text-primary transition hover:bg-primary/10"
        >
          AI Assistant
        </Link>
      </header>

      {/* Filter bar */}
      <FilterBar filters={filters} onChange={handleFilterChange} />

      {/* Main content */}
      <div className="flex flex-1 flex-col overflow-hidden lg:flex-row">

        {/* Left panel — card list */}
        <aside className="flex h-[48%] w-full min-w-0 max-w-none flex-shrink-0 flex-col overflow-hidden border-b bg-white shadow-sm lg:h-auto lg:w-[44%] lg:min-w-[460px] lg:max-w-[760px] lg:border-b-0 lg:border-r xl:w-[42%] 2xl:w-[40%]">
          <PlaceCardList
            places={places}
            hoveredId={hoveredId}
            onHover={setHoveredId}
            isLoading={isLoading}
            isError={isError && !data}
            onRetry={() => refetch()}
            highlightedIds={highlightedIds}
          />
        </aside>

        {/* Right panel — map */}
        <main className="relative min-h-0 min-w-0 flex-1">
          {visibleHighlightedPlaces.length > 0 && (
            <div className="absolute left-4 top-4 z-[500] flex max-w-[calc(100%-2rem)] items-center gap-2 rounded-full border border-amber-200 bg-white/95 px-3 py-2 text-xs font-medium text-slate-700 shadow-md">
              <span>
                Showing {visibleHighlightedPlaces.length} AI-recommended{" "}
                {visibleHighlightedPlaces.length === 1 ? "place" : "places"}
              </span>
              <button
                type="button"
                onClick={() => setRecommendationsDismissed(true)}
                className="font-semibold text-primary underline"
              >
                Clear
              </button>
            </div>
          )}
          <LeafletMap
            places={places}
            hoveredId={hoveredId}
            onHover={setHoveredId}
            highlightedIds={highlightedIds}
            recommendedPlaces={visibleHighlightedPlaces}
          />
        </main>

      </div>
      <AIChatPanel
        open={chatOpen}
        onToggle={toggleChat}
        chat={chat}
        filters={filters}
        onHoverPlace={setHoveredId}
        onSelectPlace={openPlace}
      />
    </div>
  );
}
