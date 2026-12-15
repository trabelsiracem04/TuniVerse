import axios from "axios";
import type { PlacesResponse, PlaceDetail, FilterOptions, PlaceFilters } from "../types";

// Local dev: "/api/v1" goes through the Vite proxy to localhost:8000.
// Production (Vercel): set VITE_API_URL to the Render URL, e.g. https://tuniverse-api.onrender.com/api/v1
export const API_BASE_URL = (import.meta.env.VITE_API_URL || "/api/v1").replace(/\/+$/, "");

const api = axios.create({
  baseURL: API_BASE_URL,
});

export const placesApi = {
  // Returns top 100 places by recommendation score
  getPlaces: (filters: Partial<PlaceFilters>, limit = 100, offset = 0) =>
    api
      .get<PlacesResponse>("/places", {
        params: { ...filters, limit, offset },
      })
      .then((r) => r.data),

  getPlace: (id: number) =>
    api.get<PlaceDetail>(`/places/${id}`).then((r) => r.data),

  getFilters: () =>
    api.get<FilterOptions>("/places/filters").then((r) => r.data),

  getPlaceSimilar: (id: number) =>
    api.get<PlacesResponse>(`/places/${id}/similar`).then((r) => r.data),
};
