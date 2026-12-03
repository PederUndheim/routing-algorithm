import { useEffect, useRef, useState, type RefObject } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { BASEMAPS, STEEPNESS, type BasemapId, type SteepnessId } from "./layers";
import { corridorImageUrl, loadRegions, trackIndexUrl, trackTileUrl } from "./data";

/** A TileLayer that asks only for the tiles its index lists - the track
 *  tiles exist only near corridors, so most tiles in view do not. Same idea
 *  as the main app's IndexedTileLayer. */
export class IndexedLayer extends L.TileLayer {
  constructor(url: string, private present: Set<string>, options: L.TileLayerOptions) {
    super(url, options);
  }

  createTile(coords: L.Coords, done: L.DoneCallback): HTMLElement {
    if (this.present.has(`${coords.z}/${coords.x}/${coords.y}`)) {
      return super.createTile(coords, done);
    }
    const empty = document.createElement("div");
    setTimeout(() => done(undefined, empty), 0);
    return empty;
  }
}

type TrackIndex = { version: number; present: Set<string> };
let trackIndex: Promise<TrackIndex> | null = null;
const loadTrackIndex = (code: string) => {
  trackIndex ??= fetch(trackIndexUrl(code))
    .then((r) => {
      if (!r.ok) throw new Error(`spordata: ${r.status}`);
      return r.json();
    })
    .then(({ version, tiles }: { version?: number; tiles: Record<string, string[]> }) => ({
      version: version ?? 0,
      present: new Set(Object.entries(tiles).flatMap(([z, xy]) => xy.map((t) => `${z}/${t}`))),
    }));
  // A failed fetch is not kept, so toggling the layer again retries.
  trackIndex.catch(() => (trackIndex = null));
  return trackIndex;
};

// In its class colour, as the hazard map draws it. The PNG carries its own alpha ramp, fading
// to nothing at the edge of the band; this is on top of that.
export const CORRIDOR_OPACITY = 0.5;

/** What Kartlag sets. The big map and the corridor window both follow it. */
export type LayerSettings = {
  code: string;
  basemap: BasemapId;
  steepness: SteepnessId | null;
  tracks: boolean;
  opacity: number;
};

/** A Leaflet map in `host`, with the panes both maps draw into (bottom to
 *  top): steepness, region borders, corridor pictures, corridor shapes and
 *  dots, tracks, region names. Tracks
 *  go over the corridor, as in the review: whether the band follows them is
 *  much of what there is to judge. */
export function useLeafletMap(host: RefObject<HTMLDivElement | null>, minZoom: number): L.Map | null {
  const [map, setMap] = useState<L.Map | null>(null);
  useEffect(() => {
    const m = L.map(host.current!, {
      zoomControl: false, minZoom, maxZoom: 17, zoomSnap: 0.25, keyboard: false,
    }).setView([65, 14], 5);
    ([["steepness", 350], ["regions", 380], ["corridor", 400], ["shapes", 410], ["tracks", 420], ["regionNames", 440]] as const)
      .forEach(([name, z]) => (m.createPane(name).style.zIndex = String(z)));
    // Both bottom left; a bottom corner stacks the last-added on top, so the
    // zoom buttons sit above the scale bar.
    L.control.scale({ imperial: false }).addTo(m);
    L.control.zoom({ position: "bottomleft", zoomInTitle: "Zoom inn", zoomOutTitle: "Zoom ut" }).addTo(m);
    setMap(m);
    return () => {
      m.remove();
      setMap(null);
    };
  }, [host, minZoom]);
  return map;
}

/** The basemap, steepness and track layers Kartlag asks for. */
export function useMapLayers(map: L.Map | null, { code, basemap, steepness, tracks, opacity }: LayerSettings) {
  const steepLayer = useRef<L.TileLayer | null>(null);

  useEffect(() => {
    if (!map) return;
    const def = BASEMAPS[basemap];
    const layer = L.tileLayer(def.url, {
      maxNativeZoom: def.maxNativeZoom, maxZoom: 17, attribution: def.attribution,
    }).addTo(map);
    return () => void layer.remove();
  }, [map, basemap]);

  useEffect(() => {
    if (!map || !steepness) return;
    const def = STEEPNESS[steepness];
    const layer = L.tileLayer(def.url, {
      pane: "steepness", maxNativeZoom: def.maxNativeZoom, maxZoom: 17,
      attribution: def.attribution, opacity,
    }).addTo(map);
    steepLayer.current = layer;
    return () => {
      layer.remove();
      steepLayer.current = null;
    };
    // opacity is applied by its own effect; recreating on every slider move
    // would reload every tile.
  }, [map, steepness]);

  useEffect(() => {
    steepLayer.current?.setOpacity(opacity);
  }, [opacity, steepness, map]);

  useEffect(() => {
    if (!map || !tracks) return;
    let cancelled = false;
    let layer: L.TileLayer | null = null;
    loadTrackIndex(code).then(({ version, present }) => {
      if (cancelled) return;
      layer = new IndexedLayer(trackTileUrl(code, version), present, {
        pane: "tracks", maxNativeZoom: 13, maxZoom: 17, minZoom: 9,
      }).addTo(map);
    }, () => undefined);
    return () => {
      cancelled = true;
      layer?.remove();
    };
  }, [map, tracks, code]);
}

/** Dark blue: apart from Norgeskart's purple county borders and grey paths. */
const REGION_BORDER = "#1e3a8a";

/** NVE's forecast regions: the borders, and on the big map their names -
 *  shown only between the zooms `names` gives, where they help find one's way. */
export function useRegionBorders(map: L.Map | null, names: [number, number] | null = null) {
  useEffect(() => {
    if (!map) return;
    let cancelled = false;
    const added: L.Layer[] = [];
    const pane = map.getPane("regionNames")!;
    const showNames = () => {
      const zoom = map.getZoom();
      pane.style.display = names !== null && zoom >= names[0] && zoom <= names[1] ? "" : "none";
    };
    loadRegions().then((regions) => {
      if (cancelled) return;
      added.push(L.geoJSON(regions, {
        pane: "regions", interactive: false,
        style: { color: REGION_BORDER, weight: 1.5, opacity: 0.7, dashArray: "7 5", fill: false },
      }).addTo(map));
      if (names === null) return;
      for (const f of regions.features) {
        const [lon, lat] = f.properties.label;
        const icon = L.divIcon({ className: "region-label", html: f.properties.name, iconSize: undefined });
        added.push(L.marker([lat, lon], { icon, pane: "regionNames", interactive: false, keyboard: false }).addTo(map));
      }
    }, () => undefined);
    map.on("zoomend", showNames);
    showNames();
    return () => {
      cancelled = true;
      map.off("zoomend", showNames);
      added.forEach((l) => l.remove());
    };
  }, [map, names?.[0], names?.[1]]);
}

type Props = {
  layers: LayerSettings;
  corridorId: number;
  /** The corridor image's bounds: where it goes, and what to zoom to. */
  bbox: [number, number, number, number];
};

/** One corridor, framed to fit: the map in the corridor window. */
export function MapView({ layers, corridorId, bbox }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const map = useLeafletMap(host, 5);
  useMapLayers(map, layers);
  useRegionBorders(map);
  const [w, s, e, n] = bbox;

  useEffect(() => {
    if (!map) return;
    const layer = L.imageOverlay(corridorImageUrl(corridorId), [[s, w], [n, e]], {
      pane: "corridor", opacity: CORRIDOR_OPACITY, interactive: false,
    }).addTo(map);
    return () => void layer.remove();
  }, [map, corridorId, w, s, e, n]);

  useEffect(() => {
    map?.fitBounds([[s, w], [n, e]], { padding: [40, 40], maxZoom: 15, animate: false });
  }, [map, w, s, e, n]);

  return <div ref={host} className="map" />;
}
