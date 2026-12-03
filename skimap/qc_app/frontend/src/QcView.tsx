import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchFeedback, resetTestUser, saveRegions } from "./api";
import { Avatar } from "./App";
import { BigMap } from "./BigMap";
import { CorridorList } from "./CorridorList";
import { prefetchCorridor } from "./data";
import { NO_FILTERS, applyFilters, stepFrom, type Filters } from "./filters";
import { ChevronLeft, ChevronRight, CloseIcon, KeyboardIcon, ListIcon } from "./icons";
import type { KastModel } from "./kastModels";
import type { BasemapId, SteepnessId } from "./layers";
import { MapView, type LayerSettings } from "./MapView";
import { CommentPanel, LayerPanel, MapClassPanel, ModelImage, ShortcutHelp, SuggestPanel } from "./panels";
import { RegionPicker } from "./RegionPicker";
import type { SaveQueue, SaveStatus } from "./saveQueue";
import {
  EMPTY_FEEDBACK, KAST_COLOUR, KAST_LABEL, hasFeedback, type CorridorIndex, type CorridorInfo, type Feedback,
  type FeedbackPatch, type KastClass, type User,
} from "./types";

type Props = {
  code: string;
  user: User;
  index: CorridorIndex;
  queue: SaveQueue;
  status: SaveStatus;
  onUser: (u: User) => void;
  onLeave: () => void;
};

type MapSettings = { basemap: BasemapId; steepness: SteepnessId | null; tracks: boolean; opacity: number };
const DEFAULT_MAP: MapSettings = { basemap: "topo", steepness: "bratthet", tracks: false, opacity: 0.3 };
const MAP_KEY = "kvalitet.map.v1";
const LAYERS_FOLDED_KEY = "kvalitet.layersFolded.v2";   // v1 was saved folded for everyone
const TEXT_DELAY_MS = 800;

const remembered = <T,>(key: string, fallback: T): T => {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return fallback;
    const value = JSON.parse(raw);
    return typeof fallback === "object" && fallback !== null ? { ...fallback, ...value } : value;
  } catch {
    return fallback;
  }
};
const remember = (key: string, value: unknown) => {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // only a convenience
  }
};

/** The app: the big map with every corridor in the user's regions, and a
 *  corridor window over it when one is open. The sidebar follows the window:
 *  the list when none is open, the corridor and the user's feedback when one
 *  is. */
export function QcView({ code, user, index, queue, status, onUser, onLeave }: Props) {
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [feedback, setFeedback] = useState<Record<number, Feedback>>({});
  /** The corridor in the window, or null: the big map and the list. */
  const [currentId, setCurrentId] = useState<number | null>(null);
  const lastKey = `kvalitet.last.${user.id}`;
  /** The last one opened, marked in the list. */
  const [lastId, setLastId] = useState<number | null>(() => remembered<{ id: number | null }>(lastKey, { id: null }).id);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  /** The list over the corridor's panels, with the window still open. */
  const [listOpen, setListOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [regionsOpen, setRegionsOpen] = useState(false);
  const [model, setModel] = useState<KastModel | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [classError, setClassError] = useState<string | null>(null);
  const [mapSettings, setMapSettings] = useState<MapSettings>(() => remembered(MAP_KEY, DEFAULT_MAP));
  const [layersFolded, setLayersFolded] = useState<boolean>(() => remembered(LAYERS_FOLDED_KEY, false));

  // --- load ------------------------------------------------------------------

  const load = useCallback(() => {
    setLoadError(null);
    fetchFeedback(code, user.id).then(({ feedback: rows }) => {
      const next: Record<number, Feedback> = {};
      for (const [id, row] of Object.entries(rows)) next[Number(id)] = row;
      // Changes still on their way go on top.
      for (const op of queue.pending) {
        if (op.user === user.id) next[op.corridor] = { ...(next[op.corridor] ?? EMPTY_FEEDBACK), ...op.patch };
      }
      setFeedback(next);
      setLoaded(true);
    }, (e: Error) => setLoadError(e.message));
  }, [code, user.id, queue]);

  useEffect(load, [load]);

  // --- derived --------------------------------------------------------------

  /** Every corridor in the user's regions, in id order (north to south). */
  const mine = useMemo(() => {
    const regions = new Set(user.regions);
    return index.corridors.filter((c) => regions.has(c.region));
  }, [index, user.regions]);

  const shown = useMemo(() => applyFilters(mine, feedback, filters), [mine, feedback, filters]);
  const given = useMemo(() => mine.filter((c) => hasFeedback(feedback[c.id])).length, [mine, feedback]);

  const current = mine.find((c) => c.id === currentId) ?? null;
  const mineFb = (currentId !== null && feedback[currentId]) || EMPTY_FEEDBACK;
  const position = current ? shown.findIndex((c) => c.id === current.id) + 1 : 0;

  // A region taken away while its corridor was open: close the window.
  useEffect(() => {
    if (currentId !== null && !current) setCurrentId(null);
  }, [currentId, current]);

  useEffect(() => {
    if (currentId === null) return;
    for (const n of [stepFrom(shown, currentId, 1), stepFrom(shown, currentId, -1)]) {
      if (n !== null) prefetchCorridor(n);
    }
  }, [currentId, shown]);

  useEffect(() => remember(MAP_KEY, mapSettings), [mapSettings]);
  useEffect(() => remember(LAYERS_FOLDED_KEY, layersFolded), [layersFolded]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 2500);
    return () => clearTimeout(t);
  }, [toast]);

  // --- actions -------------------------------------------------------------

  /** Open a corridor in the window (or show another in it). */
  const go = useCallback((id: number | null) => {
    if (id === null) return;
    queue.flush();
    setCurrentId(id);
    setLastId(id);
    setListOpen(false);
    setClassError(null);
    remember(lastKey, { id });
  }, [queue, lastKey]);

  const close = useCallback(() => {
    queue.flush();
    setCurrentId(null);
    setListOpen(false);
    setClassError(null);
  }, [queue]);

  const step = useCallback((dir: 1 | -1) => {
    if (currentId === null) return;
    const next = stepFrom(shown, currentId, dir);
    if (next === null) setToast(dir === 1 ? "Siste korridor i listen" : "Første korridor i listen");
    go(next);
  }, [shown, currentId, go]);

  const write = useCallback((patch: FeedbackPatch, delayMs = 0) => {
    if (currentId === null) return;
    setFeedback((prev) => ({ ...prev, [currentId]: { ...(prev[currentId] ?? EMPTY_FEEDBACK), ...patch } }));
    queue.push(user.id, currentId, patch, delayMs);
  }, [currentId, queue, user.id]);

  /** The class the corridor should have - never the one it has. */
  const suggest = (kast: KastClass | null) => {
    if (!current) return;
    if (kast !== null && kast === current.kast) {
      setClassError(`Korridoren har allerede klassen ${KAST_LABEL[kast]} – velg en annen klasse, eller la være.`);
      return;
    }
    setClassError(null);
    write({ kast });
  };

  const setMap = (patch: Partial<MapSettings>) => setMapSettings((m) => ({ ...m, ...patch }));
  const layers: LayerSettings = useMemo(() => ({ code, ...mapSettings }), [code, mapSettings]);

  const resetTest = async () => {
    if (!confirm("Slette alt test-brukeren har lagret?")) return;
    try {
      const { removed } = await resetTestUser(code);
      setToast(`Slettet ${removed} tilbakemeldinger`);
      load();
    } catch (e) {
      setToast((e as Error).message);
    }
  };

  // --- keyboard: arrows and Space, nothing else (and Esc to close) ------------------

  const keyHandler = useRef<(e: KeyboardEvent) => void>(() => undefined);
  keyHandler.current = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const target = e.target as HTMLElement;
    if (target.closest("textarea, input, select")) {
      if (e.key === "Escape") target.blur();
      if (target instanceof HTMLTextAreaElement && !e.shiftKey) {
        const { selectionStart: from, selectionEnd: to, value } = target;
        const atEnd = from === to && to === value.length;
        const atStart = from === to && from === 0;
        if ((e.key === "ArrowRight" && atEnd) || (e.key === "ArrowLeft" && atStart)) {
          e.preventDefault();
          target.blur();
          step(e.key === "ArrowRight" ? 1 : -1);
        }
      }
      return;
    }
    if (helpOpen || model || regionsOpen) {
      if (e.key === "Escape") {
        setHelpOpen(false);
        setModel(null);
        setRegionsOpen(false);
      }
      return;
    }
    if (e.key === "Escape") {
      if (listOpen) setListOpen(false);
      else close();
      return;
    }
    const actions: Record<string, () => void> = {
      ArrowRight: () => step(1),
      ArrowLeft: () => step(-1),
      " ": () => setMap({ tracks: !mapSettings.tracks }),
    };
    const action = actions[e.key];
    if (action) {
      e.preventDefault();
      action();
    }
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => keyHandler.current(e);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // --- render --------------------------------------------------------------

  if (loadError) {
    return (
      <div className="center-screen">
        <p>Kunne ikke hente tilbakemeldingene dine: {loadError}</p>
        <button className="primary-btn" onClick={load}>Prøv igjen</button>
      </div>
    );
  }

  const layerPanel = (folded?: boolean) => (
    <LayerPanel basemap={mapSettings.basemap} steepness={mapSettings.steepness}
                tracks={mapSettings.tracks} opacity={mapSettings.opacity}
                onBasemap={(basemap) => setMap({ basemap })}
                onSteepness={(steepness) => setMap({ steepness })}
                onTracks={(tracks) => setMap({ tracks })}
                onOpacity={(opacity) => setMap({ opacity })}
                {...(folded === undefined ? {} : { folded, onFold: setLayersFolded })} />
  );

  const list = (
    <CorridorList all={mine} shown={shown} feedback={feedback} currentId={currentId ?? lastId}
                  filters={filters} onFilters={setFilters} onPick={go} />
  );

  return (
    <div className="app">
      <div className="map-area">
        <BigMap layers={layers} everyone={index.corridors} corridors={mine} feedback={feedback} openId={currentId} onPick={go} />
        {current && <CorridorWindow corridor={current} layers={layers} onClose={close} />}
      </div>
      <aside className="sidebar">
        {current ? (
          <header className="head">
            <div className="head-nav">
              <button className="tool-btn" title="Hurtigtaster" onClick={() => setHelpOpen(true)}><KeyboardIcon /></button>
              <button className="nav-btn" title="Forrige (←)" onClick={() => step(-1)}><ChevronLeft /></button>
              <div className="head-title">
                <div className="cid">{current.id}</div>
                <div className="meta">{current.region}</div>
              </div>
              <button className="nav-btn" title="Neste (→)" onClick={() => step(1)}><ChevronRight /></button>
              <button className={`tool-btn ${listOpen ? "on" : ""}`} title="Korridorliste og filter"
                      onClick={() => setListOpen((o) => !o)}>{listOpen ? <CloseIcon /> : <ListIcon />}</button>
            </div>
            <div className="progress">
              <div className="progress-bar" aria-hidden="true">
                <div style={{ width: `${shown.length ? (100 * position) / shown.length : 0}%` }} />
              </div>
              <span>{position || "–"} av {shown.length}</span>
            </div>
          </header>
        ) : (
          <header className="head head-list">
            <div className="head-nav">
              <div className="head-title left">
                <div className="list-title">Korridorer</div>
                <div className="meta">
                  {user.regions.length === 1 ? user.regions[0] : `${user.regions.length} regioner`} · {mine.length} korridorer
                </div>
              </div>
              <button className="tool-btn" title="Hurtigtaster" onClick={() => setHelpOpen(true)}><KeyboardIcon /></button>
            </div>
          </header>
        )}

        {!loaded ? (
          <div className="empty">Henter …</div>
        ) : !mine.length ? (
          <div className="empty">Ingen korridorer i regionene dine.</div>
        ) : !current ? (
          <div className="list-view">
            {layerPanel(layersFolded)}
            {list}
          </div>
        ) : listOpen ? (
          list
        ) : (
          <div className="panels">
            {layerPanel()}
            <MapClassPanel kast={current.kast} onShowModel={setModel} />
            <div className="feedback-part">
              <div className="feedback-title">
                <span>Din tilbakemelding</span>
                {hasFeedback(mineFb) && <span className="given">Registrert</span>}
              </div>
              <SuggestPanel chosen={mineFb.kast} onPick={suggest} error={classError} />
              <CommentPanel note={mineFb.note} onNote={(note) => write({ note }, TEXT_DELAY_MS)}
                            onDone={() => queue.flush()} />
            </div>
          </div>
        )}

        <footer className="footer">
          <span className="who">
            <Avatar user={user} size={26} />
            <span className="who-name">{user.name}</span>
            <button className="link" onClick={() => setRegionsOpen(true)}>Regioner</button>
            <button className="link" onClick={onLeave}>Bytt bruker</button>
            {user.test && <button className="link" onClick={resetTest}>Nullstill</button>}
          </span>
          <span className="footer-right">
            <span className="given-count" title="Korridorer du har gitt tilbakemelding på">{given} gitt</span>
            <SaveBadge status={status} />
          </span>
        </footer>
      </aside>
      {helpOpen && <ShortcutHelp onClose={() => setHelpOpen(false)} />}
      {model && <ModelImage model={model} onClose={() => setModel(null)} />}
      {regionsOpen && (
        <RegionsModal code={code} user={user} index={index} onClose={() => setRegionsOpen(false)}
                      onSaved={(u) => { onUser(u); setRegionsOpen(false); setFilters(NO_FILTERS); }} />
      )}
      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}

/** One corridor, in a window over the big map: closed with its button, Esc,
 *  or a click on the big map around it. */
function CorridorWindow({ corridor, layers, onClose }: {
  corridor: CorridorInfo; layers: LayerSettings; onClose: () => void;
}) {
  return (
    <div className="window-back" onClick={onClose}>
      <div className="corridor-window" onClick={(e) => e.stopPropagation()}>
        <div className="window-head">
          <span className="window-title">
            <b>{corridor.id}</b>
            <span className="window-region">{corridor.region}</span>
            <span className="pill" style={{ ["--kast" as string]: KAST_COLOUR[corridor.kast] }}>{KAST_LABEL[corridor.kast]}</span>
          </span>
          <button className="window-close" title="Lukk (Esc)" onClick={onClose}><CloseIcon /><span>Lukk</span></button>
        </div>
        <MapView layers={layers} corridorId={corridor.id} bbox={corridor.bbox} />
      </div>
    </div>
  );
}

function RegionsModal({ code, user, index, onClose, onSaved }: {
  code: string; user: User; index: CorridorIndex; onClose: () => void; onSaved: (u: User) => void;
}) {
  const [regions, setRegions] = useState(user.regions);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = () => {
    if (!regions.length) return setError("Velg minst én region");
    setBusy(true);
    saveRegions(code, user.id, regions).then(onSaved, (e: Error) => {
      setError(e.message);
      setBusy(false);
    });
  };
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal wide" onClick={(e) => e.stopPropagation()}>
        <h2>Regionene dine</h2>
        <p className="modal-lead">Tilbakemeldingene dine blir liggende, også i regioner du tar bort.</p>
        <RegionPicker index={index.corridors} chosen={regions} onChange={setRegions} />
        {error && <p className="error">{error}</p>}
        <div className="form-buttons">
          <button className="link" onClick={onClose}>Avbryt</button>
          <button className="primary-btn" onClick={save} disabled={busy}>{busy ? "Lagrer …" : "Lagre"}</button>
        </div>
      </div>
    </div>
  );
}

function SaveBadge({ status }: { status: SaveStatus }) {
  switch (status.kind) {
    case "saved":
      return <span className="save ok"><i />Lagret</span>;
    case "saving":
      return <span className="save busy"><i />Lagrer …</span>;
    case "retrying":
      return <span className="save warn" title={status.message}><i />Ikke lagret ennå ({status.pending}) – prøver igjen</span>;
    case "unauthorized":
      return <span className="save bad"><i />Feil tilgangskode – {status.pending} venter</span>;
    case "error":
      return <span className="save bad" title={status.message}><i />{status.message}</span>;
  }
}
