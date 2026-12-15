import { useEffect, useRef } from "react";
import type { PlaceCard } from "../../types";
import PlaceCardComponent from "../PlaceCard";

const EMPTY_HIGHLIGHTED_IDS = new Set<number>();

interface PlaceCardListProps {
  places: PlaceCard[];
  hoveredId: number | null;
  onHover: (id: number | null) => void;
  isLoading: boolean;
  isError?: boolean;
  onRetry?: () => void;
  highlightedIds?: Set<number>;
}

export default function PlaceCardList({
  places,
  hoveredId,
  onHover,
  isLoading,
  isError = false,
  onRetry,
  highlightedIds = EMPTY_HIGHLIGHTED_IDS,
}: PlaceCardListProps) {
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const firstHighlightedPlace = places.find((place) =>
      highlightedIds.has(place.id)
    );
    if (!firstHighlightedPlace) return;

    listRef.current
      ?.querySelector(`[data-place-id="${firstHighlightedPlace.id}"]`)
      ?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [highlightedIds, places]);

  if (isLoading) {
    return (
      <div className="flex flex-col gap-3 p-3">
        {Array.from({ length: 6 }).map((_, i) => (
          <SkeletonCard key={i} />
        ))}
      </div>
    );
  }

  if (isError) {
    return (
      <div role="alert" className="flex flex-col items-center justify-center h-64 text-gray-500 gap-3">
        <p className="text-sm font-medium">We couldn't load the places.</p>
        <p className="text-xs">The server may be offline. Please try again.</p>
        {onRetry && (
          <button type="button" onClick={onRetry} className="text-primary underline text-sm">
            Try again
          </button>
        )}
      </div>
    );
  }

  if (places.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center h-64 text-gray-400 gap-3">
        <span className="text-5xl">🔍</span>
        <p className="text-sm font-medium">No places match your filters.</p>
        <p className="text-xs">Try clearing some filters or searching for something else.</p>
      </div>
    );
  }

  return (
    <div ref={listRef} className="flex flex-col gap-2 p-3 overflow-y-auto h-full">
      <p className="text-xs text-gray-400 px-1 mb-1">{places.length} places found</p>
      {places.map((place) => (
        <div
          key={place.id}
          data-place-id={place.id}
          className={
            highlightedIds.has(place.id)
              ? "rounded-2xl ring-2 ring-amber-400 ring-offset-2"
              : undefined
          }
        >
          <PlaceCardComponent
            place={place}
            isHovered={hoveredId === place.id}
            onHover={onHover}
          />
        </div>
      ))}
    </div>
  );
}

function SkeletonCard() {
  return (
    <div className="flex gap-4 p-3.5 rounded-2xl border border-gray-100 bg-white animate-pulse">
      <div className="w-28 h-28 sm:w-32 sm:h-32 rounded-xl bg-gray-200 flex-shrink-0" />
      <div className="flex flex-col justify-between flex-1 py-1">
        <div className="space-y-2">
          <div className="flex justify-between items-center">
            <div className="h-4 bg-gray-200 rounded w-1/2" />
            <div className="h-4 bg-gray-200 rounded-full w-16" />
          </div>
          <div className="h-3 bg-gray-200 rounded w-full" />
          <div className="h-3 bg-gray-200 rounded w-4/5" />
        </div>
        <div className="flex gap-3">
          <div className="h-3 bg-gray-200 rounded w-16" />
          <div className="h-3 bg-gray-200 rounded w-12" />
        </div>
      </div>
    </div>
  );
}
