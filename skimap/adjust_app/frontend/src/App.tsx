import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Saver, fetchBand, fetchCorridor, fetchFinal, fetchMerged, fetchRouteRun, fetchSession, refreshInputs, reloadRoutes,
  startRouteRun, type RouteRun, type SaveState,
} from "./api";
import { CorridorList, DEFAULT_FILTERS, inScope, matches, type Filters } from "./CorridorList";
import { CheckIcon, ChevronLeft, ChevronRight, CloseIcon, KeyboardIcon, ListIcon } from "./icons";
import { InputsColumn } from "./InputsColumn";
import { LegsPanel } from "./Legs";
import { choose } from "./choice";
import type { BasemapId, SteepnessId } from "./layers";
import { MapPane, MapSync } from "./MapView";
import { ClassPanel, EditPanel, LayerPanel, ModelPanel, NotePanel, ShortcutHelp, WidthPanel } from "./panels";
import {
  EMPTY_ROW, isDone, type CorridorDetail, type LegOwn, type Merged, type Next, type Picture, type Row, type RowPatch, type Session,
} from "./types";

type MapSettings = { basemap: BasemapId; steepness: SteepnessId | null; tracks: boolean; opacity: number };
const DEFAULT_MAP: MapSettings = { basemap: "topo", steepness: "bratthet", tracks: false, opacity: 0.3 };
const MAP_KEY = "justering.map.v1";
const FILTER_KEY = "justering.filters.v3";
const LAST_KEY = "justering.last";
const TEXT_DELAY_MS = 800;

const remembered = <T,>(key: string, fallback: T): T => {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return fallback;
    const value = JSON.parse(raw);
    return fallback && typeof fallback === "object" ? { ...fallback, ...value } : value;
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

type Lower = { pictures: Picture[]; message: string | null };

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rows, setRows] = useState<Record<number, Row | null>>({});
  const [filters, setFilters] = useState<Filters>(() => remembered(FILTER_KEY, DEFAULT_FILTERS));
  const [currentId, setCurrentId] = useState<number | null>(() => remembered<number | null>(LAST_KEY, null));
  const [detail, setDetail] = useState<CorridorDetail | null>(null);
  const [finalPic, setFinalPic] = useState<Picture | null>(null);
  const [lower, setLower] = useState<Lower>({ pictures: [], message: null });
  const [listOpen, setListOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [save, setSave] = useState<SaveState>({ kind: "saved" });
  const [mapSettings, setMapSettings] = useState<MapSettings>(() => remembered(MAP_KEY, DEFAULT_MAP));
  const [focus, setFocus] = useState<number | null>(null);
  // For screenshots: one pane alone over the map side, and (F) the side columns hidden.
  const [solo, setSolo] = useState<"now" | "chosen" | null>(null);
  const [full, setFull] = useState(false);
  const toggleSolo = (pane: "now" | "chosen") => setSolo((s) => (s === pane ? null : pane));
  const sync = useMemo(() => new MapSync(), []);

  // A save answers with the corridor's round-2 plan too: what it becomes and
  // what it still needs, for the list and the Legger panel.
  const saver = useMemo(() => new Saver((id, row, next: Next) => {
    setRows((r) => ({ ...r, [id]: { ...(r[id] ?? row), updatedAt: row.updatedAt } }));
    setSession((s) => s && {
      ...s,
      corridors: s.corridors.map((c) => c.id === id
        ? { ...c, next: { action: next.action, attention: next.attention, warnings: next.warnings } } : c),
    });
    setDetail((d) => (d && d.id === id ? { ...d, next } : d));
  }), []);
  useEffect(() => saver.subscribe(setSave), [saver]);

  const load = useCallback(() => {
    setError(null);
    fetchSession().then((s) => {
      setSession(s);
      setRows(Object.fromEntries(s.corridors.map((c) => [c.id, c.plan])));
    }, (e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  // Rut på nytt: polled while it runs (also when the page opens mid-run);
  // at the end the server has read the routes, so everything loads again.
  const [routeRun, setRouteRun] = useState<RouteRun | null>(null);
  useEffect(() => {
    fetchRouteRun().then(setRouteRun, () => undefined);
  }, []);
  useEffect(() => {
    if (!routeRun?.running) return;
    const t = setInterval(() => {
      fetchRouteRun().then((r) => {
        setRouteRun(r);
        if (r.running) return;
        setToast(r.error ?? (r.rc === 0 ? "Rutingen er ferdig – lest inn" : `Rutingen feilet (rc ${r.rc}) – se ruting/logs/route_all.log`));
        load();
      }, () => undefined);
    }, 5000);
    return () => clearInterval(t);
  }, [routeRun?.running, load]);

  useEffect(() => remember(MAP_KEY, mapSettings), [mapSettings]);
  useEffect(() => remember(FILTER_KEY, filters), [filters]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 2500);
    return () => clearTimeout(t);
  }, [toast]);

  // --- the list ----------------------------------------------------------------

  const shown = useMemo(() => (session ? session.corridors.filter((c) => matches(c, rows[c.id] ?? null, filters)) : []),
    [session, rows, filters]);
  const scope = useMemo(() => (session ? session.corridors.filter((c) => inScope(c, filters)) : []), [session, filters]);
  const doneCount = scope.filter((c) => isDone(rows[c.id])).length;

  useEffect(() => {
    if (!session || (currentId !== null && session.corridors.some((c) => c.id === currentId))) return;
    const first = shown.find((c) => !isDone(rows[c.id])) ?? shown[0] ?? session.corridors[0];
    if (first) setCurrentId(first.id);
  }, [session, currentId, shown, rows]);

  const corridorRow = session?.corridors.find((c) => c.id === currentId) ?? null;
  const row: Row = (currentId !== null ? rows[currentId] : null) ?? EMPTY_ROW;

  // --- the corridor: now (top) and what is chosen (bottom) ------------------------

  useEffect(() => {
    if (currentId === null) return;
    let cancelled = false;
    setDetail(null);
    setFinalPic(null);
    setFocus(null);
    fetchCorridor(currentId).then((d) => !cancelled && setDetail(d), (e: Error) => setToast(e.message));
    fetchFinal(currentId).then((p) => !cancelled && setFinalPic(p), (e: Error) => setToast(e.message));
    return () => {
      cancelled = true;
    };
  }, [currentId]);

  const stepOf = useCallback((pct: number | null) => session?.widths.find((w) => w.pct === pct) ?? null, [session]);
  const modelLabel = useCallback((name: string) => session?.models.find((m) => m.name === name)?.label ?? name, [session]);

  // The lower pane: the corridor as it would be built, leg by leg (or one leg
  // alone when focused). Empty until something is chosen, unless the corridor
  // is rebuilt anyway (re-routed or split).
  const next = detail?.next ?? null;
  const rebuilt = next?.action === "reroute" || next?.action === "split";
  const chosen = rebuilt || row.width !== null || !!row.model || Object.keys(row.legs ?? {}).length > 0;
  const legsKey = JSON.stringify(row.legs ?? {});
  useEffect(() => {
    if (!detail || !next) return;
    if (next.action === "remove") {
      setLower({ pictures: [], message: "Korridoren slettes" });
      return;
    }
    if (!chosen) {
      setLower({ pictures: [], message: null });
      return;
    }
    const legs = next.groups.flatMap((g) => g.legs).filter((l) => focus === null || l.fid === focus);
    const notes: string[] = [];
    const wanted: Promise<Picture>[] = [];
    for (const leg of legs) {
      const c = choose(row, leg);
      const step = stepOf(c.width);
      if (!leg.models.length) notes.push(`tur ${leg.fid} er ikke rutet ennå`);
      else if (!c.model) notes.push(`velg modell for tur ${leg.fid}`);
      else if (step?.source === "routing" && !leg.wide?.[c.model]?.includes(c.width)) {
        notes.push(`tur ${leg.fid}: ${step.label} lages i neste ruting`);
      }
      else wanted.push(fetchBand(leg.fid, c.model, c.width));
    }
    const note = notes.length ? notes.join(" · ").replace(/^./, (ch) => ch.toUpperCase()) : null;
    let cancelled = false;
    setLower({ pictures: [], message: wanted.length ? "Henter …" : note });
    Promise.all(wanted).then((pictures) => !cancelled && setLower({ pictures, message: note }),
      (e: Error) => !cancelled && setLower({ pictures: [], message: e.message }));
    return () => {
      cancelled = true;
    };
    // row.legs is followed through legsKey
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail, next, chosen, row.width, row.model, legsKey, focus, stepOf]);

  // The corridor merged from its legs as saved (backend/merge.py), for a
  // corridor built from more than one leg or rebuilt: what the final set
  // gets, and what is wrong with it. Asked again after every save (a save
  // replaces detail.next).
  const [merged, setMerged] = useState<Merged | null>(null);
  const legCount = next?.groups.reduce((n, g) => n + g.legs.length, 0) ?? 0;
  const mergeable = !!next && next.action !== "remove" && (rebuilt || (legCount > 1 && chosen));
  useEffect(() => {
    setMerged(null);
    if (!detail || !next || !mergeable) return;
    let cancelled = false;
    const t = setTimeout(() => fetchMerged(detail.id).then((m) => !cancelled && setMerged(m), (e: Error) =>
      !cancelled && setMerged({ corridor: detail.id, action: next.action, groups: [
        { n: 1, id: detail.id, provisional: false, name: "", ok: false, problems: [e.message] }] })), 250);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [detail, next, mergeable]);
  const mergedPictures: Picture[] = merged?.groups.filter((g) => g.png && g.bounds)
    .map((g) => ({ png: `${g.png}?v=${(g.signature ?? "").slice(0, 10)}`, bounds: g.bounds! })) ?? [];
  const showMerged = focus === null && mergedPictures.length > 0;

  // --- actions --------------------------------------------------------------------

  const go = useCallback((id: number | null) => {
    if (id === null) return;
    void saver.flush();
    setCurrentId(id);
    remember(LAST_KEY, id);
  }, [saver]);

  const step = useCallback((dir: 1 | -1) => {
    if (currentId === null || !shown.length) return;
    const i = shown.findIndex((c) => c.id === currentId);
    const next = i === -1 ? shown[0] : shown[i + dir];
    if (!next) {
      setToast(dir === 1 ? "Siste korridor i listen" : "Første korridor i listen");
      return;
    }
    go(next.id);
  }, [currentId, shown, go]);

  const write = useCallback((patch: RowPatch, delayMs = 0) => {
    if (currentId === null) return;
    setRows((r) => ({ ...r, [currentId]: { ...(r[currentId] ?? EMPTY_ROW), ...patch } }));
    saver.push(currentId, patch, delayMs);
  }, [currentId, saver]);

  const setMap = (patch: Partial<MapSettings>) => setMapSettings((m) => ({ ...m, ...patch }));

  const setLeg = (fid: number, patch: Partial<LegOwn>) => {
    const legs = { ...(row.legs ?? {}) };
    const merged: LegOwn = { ...(legs[String(fid)] ?? { model: null, width: null }), ...patch };
    if (merged.model === null && merged.width === null) delete legs[String(fid)];
    else legs[String(fid)] = merged;
    write({ legs });
  };

  /** The consensus and validation from the live apps, then everything again. */
  const refresh = () => {
    setToast("Henter fra konsensus- og valideringsappen …");
    void saver.flush();
    refreshInputs().then(() => {
      setToast("Ferske data hentet");
      load();
      if (currentId !== null) fetchCorridor(currentId).then(setDetail, (e: Error) => setToast(e.message));
    }, (e: Error) => setToast(e.message));
  };

  /** After routing: read the routes again, then everything that depends on them. */
  const reload = () => {
    setToast("Leser inn rutene på nytt …");
    reloadRoutes().then((r) => {
      setToast(`Lest inn: ${Object.entries(r.fresh).map(([m, n]) => `${m} ${n}`).join(", ")}`);
      load();
      if (currentId !== null) fetchCorridor(currentId).then(setDetail, (e: Error) => setToast(e.message));
    }, (e: Error) => setToast(e.message));
  };

  /** Everything saved first: the run's plan reads adjust.json. */
  const startRouting = () => {
    setToast("Starter rutingen …");
    saver.flush().then(() => {
      if (saver.unsaved) throw new Error("Ikke lagret ennå – rutingen er ikke startet");
      return startRouteRun();
    }).then((r) => {
      setRouteRun(r);
      setToast("Rutingen går – du kan jobbe videre");
    }, (e: Error) => setToast(e.message));
  };

  // --- keyboard ---------------------------------------------------------------------

  const keyHandler = useRef<(e: KeyboardEvent) => void>(() => undefined);
  keyHandler.current = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const target = e.target;
    if (target instanceof HTMLElement && target.closest("textarea, input, select")) {
      if (e.key === "Escape") target.blur();
      return;
    }
    if (helpOpen) {
      if (e.key === "Escape") setHelpOpen(false);
      return;
    }
    if (e.key === "Escape" && full) return setFull(false);
    if (e.key === "Escape" && solo) return setSolo(null);
    if (e.key === "Escape") return setListOpen(false);
    const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    const actions: Record<string, () => void> = {
      f: () => setFull((f) => !f),
      "1": () => toggleSolo("now"),
      "2": () => toggleSolo("chosen"),
      ArrowRight: () => step(1),
      ArrowLeft: () => step(-1),
      " ": () => setMap({ tracks: !mapSettings.tracks }),
      n: () => detail && write({ noChange: !row.noChange }),
    };
    const action = actions[key];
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

  useEffect(() => {
    const leaving = (e: BeforeUnloadEvent) => {
      if (saver.busy) {
        void saver.flush();
        e.preventDefault();
      }
    };
    window.addEventListener("beforeunload", leaving);
    return () => window.removeEventListener("beforeunload", leaving);
  }, [saver]);

  // --- render ------------------------------------------------------------------------

  if (error) {
    return (
      <div className="center-screen">
        <p>Får ikke kontakt med serveren: {error}</p>
        <p className="lead small">Start den med <code>python-qgis.bat -m adjust_app.backend.server</code> fra skimap/.</p>
        <button className="primary-btn" onClick={load}>Prøv igjen</button>
      </div>
    );
  }
  if (!session) return <div className="center-screen">Henter …</div>;

  const meetingLabel = session.meetings.find((m) => m.id === corridorRow?.meeting)?.label ?? null;
  const position = shown.findIndex((c) => c.id === currentId) + 1;
  const pct = (n: number) => `${(100 * n) / (scope.length || 1)}%`;
  const first = detail?.parts[0];
  const nowLabel = first
    ? `${modelLabel(first.model)} · ${stepOf(first.width)?.label ?? "–"}${detail!.parts.length > 1 ? ` · ${detail!.parts.length} turer` : ""}`
    : "";
  const allLegs = next?.groups.flatMap((g) => g.legs) ?? [];
  const oneLeg = () => {
    const c = choose(row, allLegs[0]);
    return `${c.model ? modelLabel(c.model) : "–"} · ${stepOf(c.width)?.label ?? "–"}`;
  };
  const lowerLabel = !chosen || !allLegs.length ? ""
    : focus !== null ? `tur ${focus}`
      : rebuilt || allLegs.length > 1
        ? `${showMerged ? "sammenslått · " : ""}${allLegs.length} legger${next?.action === "split" ? " · to korridorer" : ""}`
        : oneLeg();
  const showLegs = !!next && (next.action !== "keep" || next.attention !== null)
    && (rebuilt || next.action === "remove" || allLegs.length > 1 || next.warnings.length > 0);
  const layers = { basemap: mapSettings.basemap, steepness: mapSettings.steepness, tracks: mapSettings.tracks, opacity: mapSettings.opacity };

  return (
    <div className={`app${full ? " full-maps" : ""}`}>
      <div className="map-stack">
        <MapPane sync={sync} {...layers} pictures={finalPic ? [finalPic] : []} bbox={corridorRow?.bbox ?? null}
                 corridorId={currentId} zoomControl label={<><b>Nå</b>{nowLabel && <> · {nowLabel}</>}</>}
                 expanded={solo === "now"} hidden={solo === "chosen"} onExpand={() => toggleSolo("now")} />
        <MapPane sync={sync} {...layers} pictures={showMerged ? mergedPictures : lower.pictures}
                 expanded={solo === "chosen"} hidden={solo === "now"} onExpand={() => toggleSolo("chosen")}
                 label={<><b>Valgt</b>{lowerLabel && <> · {lowerLabel}</>}</>}
                 message={!chosen && next?.action !== "remove" ? "Klikk en bredde eller modell for å se den her" : lower.message} />
      </div>
      <InputsColumn detail={detail} meetingLabel={meetingLabel} />
      <aside className="sidebar">
        <header className="head">
          <div className="head-nav">
            <button className="tool-btn" title="Arbeidsflyt og hurtigtaster" onClick={() => setHelpOpen(true)}><KeyboardIcon /></button>
            <button className="nav-btn" title="Forrige (←)" onClick={() => step(-1)}><ChevronLeft /></button>
            <div className="head-title">
              <div className="cid">{currentId ?? "–"}</div>
              <div className="meta">
                {corridorRow?.region ?? " "}
                {detail && ` · ${(detail.lengthM / 1000).toFixed(1)} km`}
              </div>
            </div>
            <button className="nav-btn" title="Neste (→)" onClick={() => step(1)}><ChevronRight /></button>
            <button className={`tool-btn ${listOpen ? "on" : ""}`} title="Korridorliste og filter"
                    onClick={() => setListOpen((o) => !o)}>{listOpen ? <CloseIcon /> : <ListIcon />}</button>
          </div>
          <div className="meeting-progress">
            <div className="progress-bar three" aria-hidden="true">
              <div className="settled" style={{ width: pct(doneCount) }} />
            </div>
            <div className="progress-legend">
              <span>Gjort <b>{doneCount}</b> av {scope.length}</span>
              <span>{position > 0 ? <>Nr. <b>{position}</b> av {shown.length} i listen</> : "Ikke i listen"}</span>
            </div>
          </div>
          {!listOpen && detail && (
            <button className={`nochange-btn ${row.noChange ? "on" : ""}`} aria-pressed={row.noChange}
                    onClick={() => write({ noChange: !row.noChange })}>
              {row.noChange && <CheckIcon size={16} />} Ingen endring <kbd>N</kbd>
            </button>
          )}
        </header>

        {listOpen ? (
          <CorridorList session={session} shown={shown} rows={rows} currentId={currentId} filters={filters}
                        onFilters={setFilters} onPick={(id) => { go(id); setListOpen(false); }} onReload={reload} onRefresh={refresh}
                        routeRun={routeRun} onRoute={startRouting} />
        ) : !detail ? (
          <div className="empty">Henter …</div>
        ) : (
          <div className="panels">
            <LayerPanel basemap={mapSettings.basemap} steepness={mapSettings.steepness} tracks={mapSettings.tracks}
                        opacity={mapSettings.opacity} onBasemap={(basemap) => setMap({ basemap })}
                        onSteepness={(steepness) => setMap({ steepness })} onTracks={(tracks) => setMap({ tracks })}
                        onOpacity={(opacity) => setMap({ opacity })} />
            {showLegs && next && currentId !== null && (
              <LegsPanel cid={currentId} next={next} row={row} session={session} focus={focus} onFocus={setFocus}
                         merged={mergeable ? merged : null}
                         onLeg={setLeg} onDone={(legsDone: boolean) => write({ legsDone })} />
            )}
            <ClassPanel row={row} detail={detail} onSet={(p) => write(p)} />
            <WidthPanel steps={session.widths} now={first?.width ?? null} chosen={row.width} onPick={(width) => write({ width })} />
            <ModelPanel models={session.models} detail={detail} chosen={row.model} onPick={(model) => write({ model })} />            <EditPanel row={row} detail={detail} onSet={(p) => write(p)} onText={(p) => write(p, TEXT_DELAY_MS)}
                       onTextDone={() => void saver.flush()} />
            <NotePanel row={row} onNote={(note) => write({ note }, TEXT_DELAY_MS)} onTextDone={() => void saver.flush()} />
          </div>
        )}

        <footer className="footer">
          <span className="who"><span className="meeting-name">Korridorjustering</span></span>
          <SaveBadge state={save} />
        </footer>
      </aside>
      {helpOpen && <ShortcutHelp onClose={() => setHelpOpen(false)} />}
      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}

function SaveBadge({ state }: { state: SaveState }) {
  switch (state.kind) {
    case "saved": return <span className="save ok"><i />Lagret</span>;
    case "saving": return <span className="save busy"><i />Lagrer …</span>;
    case "error": return <span className="save bad" title={state.message}><i />Ikke lagret: {state.message}</span>;
  }
}
