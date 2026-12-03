import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import { corridorTileUrl, loadCorridorTiles, loadOutlines } from "./data";
import { CORRIDOR_OPACITY, IndexedLayer, useLeafletMap, useMapLayers, useRegionBorders, type LayerSettings } from "./MapView";
import { KAST_CLASSES, KAST_COLOUR, KAST_LABEL, hasFeedback, type CorridorInfo, type Feedback } from "./types";

/** Zoomed in past this, the corridors look as in the skimap app: its
 *  Corridors tiles (prepare.py, "The tiles"). At it and further out, where a
 *  band is a pixel or two, each of the user's corridors is its outline
 *  filled with its class colour. */
const TILE_ZOOM = 7;
const MIN_ZOOM = 5;
/** Region names from this zoom to the next: further out they pile up, closer
 *  in the map's own names take over. */
const REGION_NAMES: [number, number] = [7, 10];

/** Zoomed in, the outlines are only there to be hovered and clicked. */
const HIDDEN: L.PathOptions = { stroke: false, fill: true, fillOpacity: 0 };
/** Zoomed out: solid, on a canvas drawn at CORRIDOR_OPACITY as a whole, so
 *  two that overlap do not blend - as the tiles. */
const filled = (colour: string): L.PathOptions => ({
  stroke: true, color: colour, weight: 3, opacity: 1, fill: true, fillColor: colour, fillOpacity: 1,
});

const DOT = L.divIcon({ className: "feedback-dot", iconSize: [12, 12] });

type Props = {
  layers: LayerSettings;
  /** Every corridor on the map, for the labels of those outside the user's regions. */
  everyone: CorridorInfo[];
  /** The user's corridors: every corridor in their regions. */
  corridors: CorridorInfo[];
  feedback: Record<number, Feedback>;
  /** The corridor in the window, if one is open. */
  openId: number | null;
  /** One click on a corridor opens it. */
  onPick: (id: number) => void;
};

const centre = (c: CorridorInfo): L.LatLngExpression => [(c.bbox[1] + c.bbox[3]) / 2, (c.bbox[0] + c.bbox[2]) / 2];
const boundsOf = (c: CorridorInfo) => L.latLngBounds([c.bbox[1], c.bbox[0]], [c.bbox[3], c.bbox[2]]);

/** The app's base: the corridors on the map Kartlag sets. Hover names a
 *  corridor (a label, nothing else); a click on one in the user's regions
 *  opens it in the corridor window. The ones with the user's feedback carry
 *  a dot. The tiles hold every corridor in the country; those outside the
 *  user's regions are named but do not open. */
export function BigMap({ layers, everyone, corridors, feedback, openId, onPick }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const map = useLeafletMap(host, MIN_ZOOM);
  useMapLayers(map, layers);
  useRegionBorders(map, REGION_NAMES);
  const [error, setError] = useState<string | null>(null);
  const [zoomedIn, setZoomedIn] = useState(false);
  const mine = useRef(new Map<number, CorridorInfo>());
  mine.current = new Map(corridors.map((c) => [c.id, c]));
  const pick = useRef(onPick);
  pick.current = onPick;

  // Tiles zoomed in, filled shapes zoomed out.
  useEffect(() => {
    if (!map) return;
    const shapesPane = map.getPane("shapes")!;
    shapesPane.style.opacity = String(CORRIDOR_OPACITY);
    const update = () => {
      const tiles = map.getZoom() > TILE_ZOOM;
      setZoomedIn(tiles);
      map.getPane("corridor")!.style.display = tiles ? "" : "none";
    };
    map.on("zoomend", update);
    update();
    return () => void map.off("zoomend", update);
  }, [map]);

  useEffect(() => {
    if (!map) return;
    let cancelled = false;
    let layer: L.TileLayer | null = null;
    loadCorridorTiles().then(({ maxZoom, present }) => {
      if (cancelled) return;
      layer = new IndexedLayer(corridorTileUrl, present, {
        pane: "corridor", maxNativeZoom: maxZoom, maxZoom: 17, opacity: CORRIDOR_OPACITY,
      }).addTo(map);
    }, (e: Error) => setError(e.message));
    return () => {
      cancelled = true;
      layer?.remove();
    };
  }, [map]);

  // The user's regions in view, when they change.
  useEffect(() => {
    if (!map) return;
    if (!corridors.length) return void map.setView([65, 14], MIN_ZOOM);
    const all = L.latLngBounds([]);
    for (const c of corridors) all.extend(boundsOf(c));
    map.fitBounds(all, { padding: [30, 30], animate: false });
  }, [map, corridors]);

  // The shapes, one canvas for all: filled zoomed out (the user's only),
  // invisible but hoverable zoomed in.
  const shapes = useRef<L.GeoJSON | null>(null);
  // One canvas for this map, kept: a renderer stays on the map after its
  // layers go, and a stale (empty) canvas on top would take every click.
  const renderer = useRef<L.Canvas | null>(null);
  useEffect(() => {
    if (!map) return;
    const canvas = L.canvas({ pane: "shapes" });
    renderer.current = canvas;
    return () => {
      canvas.remove();
      renderer.current = null;
    };
  }, [map]);
  useEffect(() => {
    if (!map) return;
    let cancelled = false;
    const all = new Map(everyone.map((c) => [c.id, c]));
    loadOutlines().then((outlines) => {
      if (cancelled) return;
      // Hardest first, so the easiest draws on top (and takes the click), as
      // in the tiles.
      const order = { black: 0, red: 1, blue: 2, green: 3 };
      const stacked = { ...outlines, features: [...outlines.features].sort((a, b) =>
        order[all.get(a.properties?.id)?.kast ?? "black"] - order[all.get(b.properties?.id)?.kast ?? "black"]) };
      shapes.current = L.geoJSON(stacked, {
        renderer: renderer.current ?? undefined,
        filter: (f) => all.has(f.properties?.id),
        onEachFeature: (f, layer) => {
          const c = all.get(f.properties.id)!;
          const theirs = mine.current.has(c.id);
          layer.bindTooltip(
            `<b>${c.id}</b>${theirs ? "" : " · utenfor regionene dine"}`,
            { sticky: true, direction: "top", offset: [0, -8], className: "corridor-label" },
          );
          if (theirs) layer.on("click", () => pick.current(c.id));
        },
      } as L.GeoJSONOptions).addTo(map);
      restyle();
    }, (e: Error) => setError(e.message));
    return () => {
      cancelled = true;
      shapes.current?.remove();
      shapes.current = null;
    };
  }, [map, everyone, corridors]);

  const restyle = () => {
    shapes.current?.setStyle((f) => {
      const c = mine.current.get(f?.properties?.id);
      return !c || (map && map.getZoom() > TILE_ZOOM) ? HIDDEN : filled(KAST_COLOUR[c.kast]);
    });
  };
  useEffect(restyle, [zoomedIn]);

  // Dots on the corridors with the user's feedback: markers, over everything.
  useEffect(() => {
    if (!map) return;
    const group = L.layerGroup(
      corridors.filter((c) => hasFeedback(feedback[c.id])).map((c) =>
        L.marker(centre(c), { icon: DOT, keyboard: false })
          .bindTooltip(`<b>${c.id}</b> · din tilbakemelding`, {
            direction: "top", offset: [0, -6], className: "corridor-label",
          })
          .on("click", () => pick.current(c.id))),
    ).addTo(map);
    return () => void group.remove();
  }, [map, corridors, feedback]);

  // The window closed: leave the big map where that corridor is, so the
  // ones around it are next.
  const lastOpen = useRef<number | null>(null);
  useEffect(() => {
    if (openId !== null) {
      lastOpen.current = openId;
      return;
    }
    const c = lastOpen.current === null ? undefined : mine.current.get(lastOpen.current);
    if (map && c && !map.getBounds().contains(boundsOf(c))) map.panTo(centre(c), { animate: false });
  }, [openId, map]);

  const withFeedback = corridors.filter((c) => hasFeedback(feedback[c.id])).length;

  return (
    <>
      <div ref={host} className="map big-map" />
      <div className="map-legend">
        <div className="map-legend-title">{corridors.length} korridorer</div>
        <div className="map-legend-keys">
          {KAST_CLASSES.map((k) => (
            <span key={k}><i style={{ background: KAST_COLOUR[k] }} />{KAST_LABEL[k]}</span>
          ))}
          {withFeedback > 0 && <span><i className="dot" />Din tilbakemelding ({withFeedback})</span>}
        </div>
        <div className="map-legend-hint">Klikk på en korridor for å åpne den</div>
        {error && <div className="map-legend-error">{error}</div>}
      </div>
    </>
  );
}
