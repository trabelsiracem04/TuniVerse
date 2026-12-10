export interface PlaceCard {
  id: number;
  name: string;
  city: string;
  region: string;
  category: string;
  sub_category: string | null;
  short_desc: string;
  cover_image: string | null;
  latitude: number;
  longitude: number;
  rate: number;
  view_count: number;
  recommendation_score: number;
}

export interface PlaceDetail extends PlaceCard {
  description: string;
  images: string[];
  cost_estimate: string | null;
}

export interface PlacesResponse {
  total: number;
  places: PlaceCard[];
}

export interface FilterOptions {
  cities: string[];
  categories: string[];
  sub_categories: string[];
}

export interface PlaceFilters {
  category: string;
  sub_category: string;
  city: string;
  search: string;
}

export interface ChatSourcePlace {
  id: number;
  name: string;
  city: string;
  category: string;
  cover_image?: string | null;
  latitude: number;
  longitude: number;
  rate: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: ChatSourcePlace[];
  citedPlaceIds?: number[];
  notices?: string[];
  isStreaming?: boolean;
}

export type ChatStreamEvent =
  | { type: "sources"; places: ChatSourcePlace[] }
  | { type: "notice"; message: string }
  | { type: "token"; content: string }
  | { type: "cited"; ids: number[] }
  | { type: "done"; conversation_id: number }
  | { type: "error"; message: string };
