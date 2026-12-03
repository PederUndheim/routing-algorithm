import { API_BASE } from "./api";
import type { CorridorIndex } from "./types";

/** The static corridor files (prepare.py), served from Pages with the page. */
const CORRIDORS = `${import.meta.env.BASE_URL}corridors`;

/** The track tiles are behind the access code, so they come from the API
 *  and not from Pages - see backend/server.py. */
export const trackTileUrl = (code: string, version: number) =>
  `${API_BASE}/tiles/tracks/{z}/{x}/{y}.png?code=${encodeURIComponent(code)}&v=${version}`;
export const trackIndexUrl = (code: string) =>
  `${API_BASE}/tiles/tracks/index.json?code=${encodeURIComponent(code)}`;

export const loadIndex = async (): Promise<CorridorIndex> => {
  const r = await fetch(`${CORRIDORS}/index.json`);
  if (!r.ok) throw new Error(`Fant ikke korridorlisten (${r.status})`);
  return r.json();
};

/** Each corridor's outline, for the big map: a GeoJSON
 *  FeatureCollection with the corridor id as the one property. Fetched
 *  once. */
let outlines: Promise<GeoJSON.FeatureCollection> | null = null;
export const loadOutlines = () => {
  outlines ??= fetch(`${CORRIDORS}/outlines.json`).then((r) => {
    if (!r.ok) throw new Error(`Fant ikke korridorkartet (${r.status})`);
    return r.json();
  });
  outlines.catch(() => (outlines = null));
  return outlines;
};

/** The corridor in its class colour - see prepare.py. */
export const corridorImageUrl = (id: number) => `${CORRIDORS}/${String(id).padStart(4, "0")}.png`;

/** Start fetching a corridor image, so stepping to it draws at once. */
export const prefetchCorridor = (id: number) => {
  new Image().src = corridorImageUrl(id);
};

/** Every corridor as map tiles, overlaps decided, as the skimap app's
 *  Corridors layer - see prepare.py, "The tiles". The index lists the tiles
 *  that exist, so the map asks for nothing else. */
const TILES = `${import.meta.env.BASE_URL}tiles`;
export const corridorTileUrl = `${TILES}/{z}/{x}/{y}.png`;
export type CorridorTiles = { maxZoom: number; present: Set<string> };
let corridorTiles: Promise<CorridorTiles> | null = null;
export const loadCorridorTiles = () => {
  corridorTiles ??= fetch(`${TILES}/index.json`)
    .then((r) => {
      if (!r.ok) throw new Error(`Fant ikke korridorkartet (${r.status})`);
      return r.json();
    })
    .then(({ maxZoom, tiles }: { maxZoom: number; tiles: Record<string, string[]> }) => ({
      maxZoom,
      present: new Set(Object.entries(tiles).flatMap(([z, xy]) => xy.map((t) => `${z}/${t}`))),
    }));
  corridorTiles.catch(() => (corridorTiles = null));
  return corridorTiles;
};

/** NVE's forecast regions: borders, and a point for each name (prepare.py). */
export type RegionsJson = GeoJSON.FeatureCollection<GeoJSON.Geometry, { name: string; label: [number, number] }>;
let regions: Promise<RegionsJson> | null = null;
export const loadRegions = () => {
  regions ??= fetch(`${CORRIDORS}/regions.json`).then((r) => {
    if (!r.ok) throw new Error(`Fant ikke regionene (${r.status})`);
    return r.json();
  });
  regions.catch(() => (regions = null));
  return regions;
};
