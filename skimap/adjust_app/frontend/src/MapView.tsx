import { useEffect, useRef, type ReactNode } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { pngUrl, trackIndexUrl, trackTileUrl } from "./api";
import { BASEMAPS, STEEPNESS, type BasemapId, type SteepnessId } from "./layers";
import type { Picture } from "./types";
import { CollapseIcon, ExpandIcon } from "./icons";

/** Asks only for the track tiles the index lists - as in the consensus app. */
class IndexedLayer extends L.TileLayer {
  private present: Set<string>;
  constructor(url: string, present: Set<string>, options: L.TileLayerOptions) {
    super(url, options);
    this.present = present;
  }

  createTile(coords: L.Coords, done: L.DoneCallback): HTMLElement {
    if (this.present.has(`${coords.z}/${coords.x}/${coords.y}`)) return super.createTile(coords, done);
    const empty = document.createElement("div");
    setTimeout(() => done(undefined, empty), 0);
    return empty;
  }
}

type TrackIndex = { version: number; present: Set<string> };
let trackIndex: Promise<TrackIndex> | null = null;
const loadTrackIndex = () => {
  trackIndex ??= fetch(trackIndexUrl)
    .then((r) => {
      if (!r.ok) throw new Error(`spordata: ${r.status}`);
      return r.json();
    })
    .then(({ version, tiles }: { version?: number; tiles: Record<string, string[]> }) => ({
      version: version ?? 0,
      present: new Set(Object.entries(tiles).flatMap(([z, xy]) => xy.map((t) => `${z}/${t}`))),
    }));
  trackIndex.catch(() => (trackIndex = null));
  return trackIndex;
};

/** Keeps the panes on the same view: moving one moves the others. */
export class MapSync {
  private maps = new Set<L.Map>();
  private busy = false;

  add(map: L.Map) {
    const others = [...this.maps];
    this.maps.add(map);
    if (others.length) map.setView(others[0].getCenter(), others[0].getZoom(), { animate: false });
    const follow = () => {
      if (this.busy) return;
      this.busy = true;
      for (const other of this.maps) {
        if (other !== map) other.setView(map.getCenter(), map.getZoom(), { animate: false });
      }
      this.busy = false;
    };
    map.on("move zoom", follow);
    return () => {
      map.off("move zoom", follow);
      this.maps.delete(map);
    };
  }
}

const CORRIDOR_OPACITY = 0.55;

type Props = {
  sync: MapSync;
  basemap: BasemapId;
  steepness: SteepnessId | null;
  tracks: boolean;
  opacity: number;
  pictures: Picture[];
  /** Zoomed to when the corridor changes (only one pane needs it). */
  bbox?: [number, number, number, number] | null;
  corridorId?: number | null;
  /** Top-left label on the pane. */
  label: ReactNode;
  /** Shown over the middle of the pane when there is nothing to draw. */
  message?: ReactNode;
  zoomControl?: boolean;
  /** This pane alone over the whole map side (a button in its corner toggles it). */
  expanded?: boolean;
  /** The other pane is expanded. */
  hidden?: boolean;
  onExpand?: () => void;
};

export function MapPane({
  sync, basemap, steepness, tracks, opacity, pictures, bbox, corridorId, label, message, zoomControl = false,
  expanded = false, hidden = false, onExpand,
}: Props) {
  const host = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const baseLayer = useRef<L.TileLayer | null>(null);
  const steepLayer = useRef<L.TileLayer | null>(null);
  const trackLayer = useRef<L.TileLayer | null>(null);
  const corridorLayer = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    const m = L.map(host.current!, {
      zoomControl: false, minZoom: 5, maxZoom: 17, zoomSnap: 0.25, keyboard: false, attributionControl: zoomControl,
    }).setView([65, 14], 5);
    m.createPane("steepness").style.zIndex = "350";
    m.createPane("corridor").style.zIndex = "400";
    m.createPane("tracks").style.zIndex = "420";
    if (zoomControl) {
      L.control.scale({ imperial: false }).addTo(m);
      L.control.zoom({ position: "bottomleft", zoomInTitle: "Zoom inn", zoomOutTitle: "Zoom ut" }).addTo(m);
    }
    corridorLayer.current = L.layerGroup().addTo(m);
    map.current = m;
    const leave = sync.add(m);
    // The panes share the height; tell Leaflet when that changes.
    const resize = typeof ResizeObserver === "undefined" ? null
      : new ResizeObserver(() => m.invalidateSize({ animate: false }));
    resize?.observe(host.current!);
    return () => {
      resize?.disconnect();
      leave();
      m.remove();
      map.current = null;
    };
  }, [sync, zoomControl]);

  useEffect(() => {
    const def = BASEMAPS[basemap];
    baseLayer.current?.remove();
    baseLayer.current = L.tileLayer(def.url, {
      maxNativeZoom: def.maxNativeZoom, maxZoom: 17, attribution: def.attribution,
    }).addTo(map.current!);
  }, [basemap]);

  useEffect(() => {
    steepLayer.current?.remove();
    steepLayer.current = null;
    if (!steepness) return;
    const def = STEEPNESS[steepness];
    steepLayer.current = L.tileLayer(def.url, {
      pane: "steepness", maxNativeZoom: def.maxNativeZoom, maxZoom: 17, attribution: def.attribution, opacity,
    }).addTo(map.current!);
  }, [steepness]);

  useEffect(() => {
    steepLayer.current?.setOpacity(opacity);
  }, [opacity, steepness]);

  useEffect(() => {
    let cancelled = false;
    trackLayer.current?.remove();
    trackLayer.current = null;
    if (!tracks) return;
    loadTrackIndex().then(({ version, present }) => {
      if (cancelled || !map.current) return;
      trackLayer.current = new IndexedLayer(trackTileUrl(version), present, {
        pane: "tracks", maxNativeZoom: 13, maxZoom: 17, minZoom: 9,
      }).addTo(map.current);
    }, () => undefined);
    return () => {
      cancelled = true;
    };
  }, [tracks]);

  useEffect(() => {
    const group = corridorLayer.current!;
    group.clearLayers();
    for (const p of pictures) {
      const b = p.bounds;
      L.imageOverlay(pngUrl(p.png), [[b.south, b.west], [b.north, b.east]], {
        pane: "corridor", opacity: CORRIDOR_OPACITY, interactive: false,
      }).addTo(group);
    }
  }, [pictures]);

  useEffect(() => {
    if (!bbox || !map.current) return;
    const [w, s, e, n] = bbox;
    map.current.fitBounds([[s, w], [n, e]], { padding: [30, 30], maxZoom: 15, animate: false });
    // Only when the corridor changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [corridorId]);

  return (
    <div className={`pane${hidden ? " hidden" : ""}`}>
      <div ref={host} className="map" />
      <div className="pane-label">{label}</div>
      {onExpand && (
        <button className="pane-expand" onClick={onExpand}
                title={expanded ? "Vis begge kartene igjen" : "Vis bare dette kartet"}>
          {expanded ? <CollapseIcon /> : <ExpandIcon />}
        </button>
      )}
      {message && <div className="pane-message">{message}</div>}
    </div>
  );
}
