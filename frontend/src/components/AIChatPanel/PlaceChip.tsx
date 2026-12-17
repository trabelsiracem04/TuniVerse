import { MapPin } from "lucide-react";
import type { ChatSourcePlace } from "../../types";

interface PlaceChipProps {
  place: ChatSourcePlace;
  onHoverPlace?: (id: number | null) => void;
  onSelectPlace?: (place: ChatSourcePlace) => void;
}

/** A small card for a place the assistant recommended: hover shows it on the map. */
export default function PlaceChip({ place, onHoverPlace, onSelectPlace }: PlaceChipProps) {
  return (
    <button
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
        <span className="block truncate text-[11px] text-slate-500">{place.city}</span>
      </span>
    </button>
  );
}
