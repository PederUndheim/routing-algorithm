import { useEffect, useRef, type ReactNode } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { pngUrl } from "./api";
import { BASEMAPS, STEEPNESS, type BasemapId, type SteepnessId } from "./layers";
import { CLASS_COLOUR, type ClassName, type Picture } from "./types";
import { CollapseIcon, ExpandIcon } from "./icons";

/** Keeps the panes on the same view: moving one moves the others - as in Korridorjustering. */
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

type Props = {
  sync: MapSync;
  basemap: BasemapId;
  steepness: SteepnessId | null;
  steepOpacity: number;
  corridorOpacity: number;
  picture: Picture | null;
  /** Each corridor's outline as drawn on its own: what is inside one and not
   *  coloured any more is what the rule took away. */
  outlines: GeoJSON.FeatureCollection | null;
  showOutlines: boolean;
  /** Zoomed to when the case changes (only one pane needs it). */
  bbox?: [number, number, number, number] | null;
  caseKey?: string | null;
  label: ReactNode;
  message?: ReactNode;
  zoomControl?: boolean;
  expanded?: boolean;
  hidden?: boolean;
  onExpand?: () => void;
};

export function MapPane({
  sync, basemap, steepness, steepOpacity, corridorOpacity, picture, outlines, showOutlines, bbox, caseKey,
  label, message, zoomControl = false, expanded = false, hidden = false, onExpand,
}: Props) {
  const host = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const baseLayer = useRef<L.TileLayer | null>(null);
  const steepLayer = useRef<L.TileLayer | null>(null);
  const image = useRef<L.ImageOverlay | null>(null);
  const lines = useRef<L.GeoJSON | null>(null);

  useEffect(() => {
    const m = L.map(host.current!, {
      zoomControl: false, minZoom: 5, maxZoom: 17, zoomSnap: 0.25, keyboard: false, attributionControl: zoomControl,
    }).setView([65, 14], 5);
    m.createPane("steepness").style.zIndex = "350";
    m.createPane("corridor").style.zIndex = "400";
    m.createPane("outlines").style.zIndex = "430";
    if (zoomControl) {
      L.control.scale({ imperial: false }).addTo(m);
      L.control.zoom({ position: "bottomleft", zoomInTitle: "Zoom inn", zoomOutTitle: "Zoom ut" }).addTo(m);
    }
    map.current = m;
    const leave = sync.add(m);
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
      pane: "steepness", maxNativeZoom: def.maxNativeZoom, maxZoom: 17, attribution: def.attribution, opacity: steepOpacity,
    }).addTo(map.current!);
    // opacity follows below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [steepness]);

  useEffect(() => {
    steepLayer.current?.setOpacity(steepOpacity);
  }, [steepOpacity, steepness]);

  useEffect(() => {
    image.current?.remove();
    image.current = null;
    if (!picture) return;
    const b = picture.bounds;
    image.current = L.imageOverlay(pngUrl(picture.png), [[b.south, b.west], [b.north, b.east]], {
      pane: "corridor", opacity: corridorOpacity, interactive: false,
    }).addTo(map.current!);
    // opacity follows below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [picture]);

  useEffect(() => {
    image.current?.setOpacity(corridorOpacity);
  }, [corridorOpacity]);

  useEffect(() => {
    lines.current?.remove();
    lines.current = null;
    if (!outlines || !showOutlines) return;
    lines.current = L.geoJSON(outlines, {
      pane: "outlines",
      interactive: false,
      style: (f) => ({
        color: CLASS_COLOUR[(f?.properties?.colour ?? "black") as ClassName],
        weight: f?.properties?.case ? 1.6 : 1,
        opacity: 0.95,
        fill: false,
      }),
    }).addTo(map.current!);
  }, [outlines, showOutlines]);

  useEffect(() => {
    if (!bbox || !map.current) return;
    const [w, s, e, n] = bbox;
    map.current.fitBounds([[s, w], [n, e]], { padding: [20, 20], maxZoom: 15, animate: false });
    // Only when the case changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseKey]);

  return (
    <div className={`pane${hidden ? " hidden" : ""}`}>
      <div ref={host} className="map" />
      <div className="pane-label">{label}</div>
      {onExpand && (
        <button className="pane-expand" onClick={onExpand}
                title={expanded ? "Vis begge kartene" : "Vis bare dette kartet"}>
          {expanded ? <CollapseIcon /> : <ExpandIcon />}
        </button>
      )}
      {message && <div className="pane-message">{message}</div>}
    </div>
  );
}
