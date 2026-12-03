import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Saver, fetchOutlines, fetchPicture, fetchSession, type SaveState } from "./api";
import { CaseList, matches, type StatusFilter } from "./CaseList";
import { ChevronLeft, ChevronRight, CloseIcon, KeyboardIcon, ListIcon } from "./icons";
import type { BasemapId, SteepnessId } from "./layers";
import { MapPane, MapSync } from "./MapView";
import { CasePanel, ChoicePanel, ClassDot, LayerPanel, NotePanel, RulePanel, ShortcutHelp } from "./panels";
import { Summary } from "./Summary";
import {
  CLASS_LABEL, EMPTY_CHOICE, SHARES, configKey, configLabel, isChosen, parseKey,
  type Choice, type ChoicePatch, type Config, type Picture, type Session,
} from "./types";

type MapSettings = {
  basemap: BasemapId; steepness: SteepnessId | null; steepOpacity: number; corridorOpacity: number; outlines: boolean;
};
const DEFAULT_MAP: MapSettings = { basemap: "topo", steepness: null, steepOpacity: 0.3, corridorOpacity: 0.5, outlines: true };   // 50 %, as the corridors are always shown
/** Which panes show: the rule alone by default - the whole map side for it. */
type Solo = "raw" | "rule" | null;
const MAP_KEY = "overlapp.map.v2";
const MEETING_KEY = "overlapp.meeting";
const LAST_KEY = "overlapp.last";
const CONFIG_KEY = "overlapp.config.v3";   // v3: presets now "lettere nesten ut"
const SOLO_KEY = "overlapp.solo";
const TEXT_DELAY_MS = 800;
const START: Config = { reach: 0, rim: 0, share: "nesten" };   // B

const remembered = <T,>(key: string, fallback: T): T => {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return fallback;
    const value = JSON.parse(raw);
    return fallback && typeof fallback === "object" && !Array.isArray(fallback) ? { ...fallback, ...value } : value;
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

export function App() {
  const [meeting, setMeeting] = useState<string>(() => remembered(MEETING_KEY, "m20261123"));
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<StatusFilter>("alle");
  const [lastByMeeting, setLastByMeeting] = useState<Record<string, number>>(() => remembered(LAST_KEY, {}));
  const currentId = lastByMeeting[meeting] ?? null;
  const [config, setConfig] = useState<Config>(() => remembered(CONFIG_KEY, START));
  const [raw, setRaw] = useState<Picture | null>(null);
  const [rule, setRule] = useState<Picture | null>(null);
  const [ruleMessage, setRuleMessage] = useState<string | null>(null);
  const [outlines, setOutlines] = useState<GeoJSON.FeatureCollection | null>(null);
  const [listOpen, setListOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [save, setSave] = useState<SaveState>({ kind: "saved" });
  const [mapSettings, setMapSettings] = useState<MapSettings>(() => remembered(MAP_KEY, DEFAULT_MAP));
  const [solo, setSolo] = useState<Solo>(() => remembered<Solo>(SOLO_KEY, "rule"));
  const [full, setFull] = useState(false);
  const sync = useMemo(() => new MapSync(), []);
  const pictures = useRef(new Map<string, Picture>());

  const saver = useMemo(() => new Saver((m, id, row) => {
    setSession((s) => (s && s.meeting === m ? { ...s, choices: { ...s.choices, [String(id)]: { ...row, note: s.choices[String(id)]?.note ?? row.note } } } : s));
  }), []);
  useEffect(() => saver.subscribe(setSave), [saver]);

  const load = useCallback(() => {
    setError(null);
    fetchSession(meeting).then(setSession, (e: Error) => setError(e.message));
  }, [meeting]);
  useEffect(load, [load]);

  useEffect(() => remember(MAP_KEY, mapSettings), [mapSettings]);
  useEffect(() => remember(MEETING_KEY, meeting), [meeting]);
  useEffect(() => remember(LAST_KEY, lastByMeeting), [lastByMeeting]);
  useEffect(() => remember(CONFIG_KEY, config), [config]);
  useEffect(() => remember(SOLO_KEY, solo), [solo]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 2500);
    return () => clearTimeout(t);
  }, [toast]);

  // --- the list ------------------------------------------------------------------

  const shown = useMemo(() => (session ? session.cases.filter((c) => matches(c, session.choices[String(c.id)], status)) : []),
    [session, status]);
  const go = useCallback((id: number | null) => {
    if (id === null) return;
    void saver.flush();
    setLastByMeeting((l) => ({ ...l, [meeting]: id }));
  }, [saver, meeting]);

  useEffect(() => {
    if (!session || session.meeting !== meeting || !session.cases.length) return;
    if (currentId !== null && session.cases.some((c) => c.id === currentId)) return;
    const first = session.cases.find((c) => !isChosen(session.choices[String(c.id)])) ?? session.cases[0];
    go(first.id);
  }, [session, meeting, currentId, go]);

  const current = session?.cases.find((c) => c.id === currentId) ?? null;
  const choice: Choice = (currentId !== null ? session?.choices[String(currentId)] : null) ?? EMPTY_CHOICE;
  const key = configKey(config);

  // --- pictures: the raw overlap and the outlines per case, the rule per configuration ----

  const picture = useCallback(async (caseId: number, cfg: string) => {
    const k = `${meeting}/${caseId}/${cfg}`;
    const hit = pictures.current.get(k);
    if (hit) return hit;
    const p = await fetchPicture(meeting, caseId, cfg);
    pictures.current.set(k, p);
    return p;
  }, [meeting]);

  useEffect(() => {
    if (!current) return;
    let cancelled = false;
    setRaw(null);
    setOutlines(null);
    picture(current.id, "raw").then((p) => !cancelled && setRaw(p), (e: Error) => setToast(e.message));
    fetchOutlines(meeting, current.id).then((o) => !cancelled && setOutlines(o), () => undefined);
    return () => {
      cancelled = true;
    };
  }, [current, meeting, picture]);

  useEffect(() => {
    if (!current) return;
    let cancelled = false;
    const k = `${meeting}/${current.id}/${key}`;
    if (!pictures.current.has(k)) setRuleMessage("Tegner …");
    picture(current.id, key).then((p) => {
      if (cancelled) return;
      setRule(p);
      setRuleMessage(null);
    }, (e: Error) => !cancelled && setRuleMessage(e.message));
    return () => {
      cancelled = true;
    };
  }, [current, meeting, key, picture]);

  // --- actions ------------------------------------------------------------------------

  const step = useCallback((dir: 1 | -1) => {
    if (!shown.length) return;
    const i = shown.findIndex((c) => c.id === currentId);
    const next = i === -1 ? shown[0] : shown[i + dir];
    if (!next) {
      setToast(dir === 1 ? "Siste korridor i listen" : "Første korridor i listen");
      return;
    }
    go(next.id);
  }, [currentId, shown, go]);

  const write = useCallback((patch: ChoicePatch, delayMs = 0) => {
    if (currentId === null) return;
    setSession((s) => s && {
      ...s, choices: { ...s.choices, [String(currentId)]: { ...(s.choices[String(currentId)] ?? EMPTY_CHOICE), ...patch } },
    });
    saver.push(meeting, currentId, patch, delayMs);
  }, [currentId, meeting, saver]);

  const toggleBest = () => {
    if (choice.best === key) return write({ best: null });
    write({ best: key, ok: [...new Set([...choice.ok, key])] });
  };
  const toggleOk = () => {
    if (choice.ok.includes(key)) return write({ ok: choice.ok.filter((k) => k !== key), best: choice.best === key ? null : choice.best });
    write({ ok: [...choice.ok, key], best: choice.best === "ingen" ? null : choice.best });
  };
  const setNone = () => write(choice.best === "ingen" ? { best: null } : { best: "ingen", ok: [] });
  const loadKey = (k: string) => {
    if (!k) return write({ best: null, ok: [] });      // Nullstill
    const c = parseKey(k);
    if (c) setConfig(c);
  };

  const stepConfig = (dim: "reach" | "rim", dir: 1 | -1) => {
    if (!session) return;
    const steps: (number | null)[] = dim === "reach" ? session.steps.reach : session.steps.rim;
    const i = steps.indexOf(config[dim]);
    const next = steps[Math.min(Math.max(i + dir, 0), steps.length - 1)];
    setConfig({ ...config, [dim]: next } as Config);
  };

  const switchMeeting = (id: string) => {
    void saver.flush();
    setSession(null);
    setMeeting(id);
  };

  const setMap = (patch: Partial<MapSettings>) => setMapSettings((m) => ({ ...m, ...patch }));

  // --- keyboard ---------------------------------------------------------------------

  const keyHandler = useRef<(e: KeyboardEvent) => void>(() => undefined);
  keyHandler.current = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const target = e.target;
    if (target instanceof HTMLElement && target.closest("textarea, input, select")) {
      if (e.key === "Escape") target.blur();
      return;
    }
    if (helpOpen || summaryOpen) {
      if (e.key === "Escape") {
        setHelpOpen(false);
        setSummaryOpen(false);
      }
      return;
    }
    if (e.key === "Escape" && full) return setFull(false);
    if (e.key === "Escape") return setListOpen(false);
    if (!session || !current) return;
    const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    const preset = /^[1-9]$/.test(k) ? session.presets[Number(k) - 1] : undefined;
    const actions: Record<string, () => void> = {
      ArrowRight: () => step(1),
      ArrowLeft: () => step(-1),
      ArrowUp: () => stepConfig(e.shiftKey ? "rim" : "reach", 1),
      ArrowDown: () => stepConfig(e.shiftKey ? "rim" : "reach", -1),
      " ": () => setSolo((s) => (s === "raw" ? "rule" : "raw")),
      t: () => setSolo((s) => (s === null ? "rule" : null)),
      f: () => setFull((f) => !f),
      b: toggleBest,
      o: toggleOk,
      "0": setNone,
      l: () => setMap({ outlines: !mapSettings.outlines }),
      n: () => setConfig({ ...config, share: SHARES[(SHARES.findIndex(([s]) => s === config.share) + 1) % SHARES.length][0] }),
    };
    const action = preset ? () => setConfig(parseKey(preset.key)!) : actions[k];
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
        <p className="lead small">Start den med <code>python-qgis.bat -m overlap_app.backend.server</code> fra skimap/.</p>
        <button className="primary-btn" onClick={load}>Prøv igjen</button>
      </div>
    );
  }
  if (!session) return <div className="center-screen">Henter …</div>;

  const done = session.cases.filter((c) => isChosen(session.choices[String(c.id)])).length;
  const position = shown.findIndex((c) => c.id === currentId) + 1;
  const pct = (v: number) => `${(100 * v) / (session.cases.length || 1)}%`;
  const layers = {
    basemap: mapSettings.basemap, steepness: mapSettings.steepness, steepOpacity: mapSettings.steepOpacity,
    corridorOpacity: mapSettings.corridorOpacity, outlines, showOutlines: mapSettings.outlines,
  };
  const caseKey = current ? `${meeting}/${current.id}` : null;
  const notBuilt = !session.built ? "Ikke klar ennå – korridorene fra dette møtet har ikke klasse." : null;
  const toggle = (pane: "raw" | "rule") => setSolo((s) => (s === pane ? null : pane));

  return (
    <div className={`app${full ? " full-maps" : ""}`}>
      <div className="map-stack">
        <MapPane sync={sync} {...layers} picture={raw} bbox={current?.bbox ?? null} caseKey={caseKey}
                 zoomControl={solo !== "rule"} label={<><b>Overlapp</b> · korridorene oppå hverandre, lettere øverst</>}
                 expanded={solo === "raw"} hidden={solo === "rule"} onExpand={() => toggle("raw")}
                 message={notBuilt} />
        <MapPane sync={sync} {...layers} picture={rule} bbox={current?.bbox ?? null} caseKey={caseKey}
                 zoomControl={solo === "rule"} label={<><b>Regel</b> · {configLabel(key, session.presets)}{choice.best === key && " · best"}{choice.best !== key && choice.ok.includes(key) && " · OK"}</>}
                 expanded={solo === "rule"} hidden={solo === "raw"} onExpand={() => toggle("rule")}
                 message={notBuilt ?? ruleMessage} />
      </div>
      <aside className="sidebar">
        <header className="head">
          <div className="head-nav">
            <button className="tool-btn" title="Hjelp og hurtigtaster" onClick={() => setHelpOpen(true)}><KeyboardIcon /></button>
            <button className="nav-btn" title="Forrige (←)" onClick={() => step(-1)}><ChevronLeft /></button>
            <div className="head-title">
              <div className="cid">{currentId ?? "–"}</div>
              <div className="meta">
                {current ? <><ClassDot colour={current.colour} /> {CLASS_LABEL[current.colour]} · {Math.round(current.share * 100)} % under lettere</> : " "}
              </div>
            </div>
            <button className="nav-btn" title="Neste (→)" onClick={() => step(1)}><ChevronRight /></button>
            <button className={`tool-btn ${listOpen ? "on" : ""}`} title="Korridorliste og oppsummering"
                    onClick={() => setListOpen((o) => !o)}>{listOpen ? <CloseIcon /> : <ListIcon />}</button>
          </div>
          <div className="meeting-progress">
            <div className="progress-bar three" aria-hidden="true">
              <div className="settled" style={{ width: pct(done) }} />
            </div>
            <div className="progress-legend">
              <span>Valgt <b>{done}</b> av {session.cases.length}</span>
              <span>{position > 0 ? <>Nr. <b>{position}</b> av {shown.length} i listen</> : "Ikke i listen"}</span>
            </div>
          </div>
          {!listOpen && (
            <div className="seg meeting-seg">
              {session.meetings.map((m) => (
                <button key={m.id} className={m.id === meeting ? "on" : ""} onClick={() => switchMeeting(m.id)}
                        title={m.built ? `${m.cases} korridorer` : "Ikke klar ennå"}>{m.label}</button>
              ))}
            </div>
          )}
        </header>

        {listOpen ? (
          <CaseList session={session} shown={shown} currentId={currentId} status={status} onStatus={setStatus}
                    onMeeting={switchMeeting} onPick={(id) => { go(id); setListOpen(false); }}
                    onSummary={() => setSummaryOpen(true)} />
        ) : !current ? (
          <div className="empty">{notBuilt ?? "Henter …"}</div>
        ) : (
          <div className="panels">
            <RulePanel session={session} config={config} picture={ruleMessage ? null : rule} choice={choice} onConfig={setConfig} />
            <ChoicePanel presets={session.presets} config={config} choice={choice} onBest={toggleBest} onOk={toggleOk}
                         onNone={setNone} onLoad={loadKey} onDropOk={(k) => write({ ok: choice.ok.filter((x) => x !== k), best: choice.best === k ? null : choice.best })} />
            <CasePanel c={current} />
            <LayerPanel basemap={mapSettings.basemap} steepness={mapSettings.steepness} steepOpacity={mapSettings.steepOpacity}
                        corridorOpacity={mapSettings.corridorOpacity} outlines={mapSettings.outlines}
                        onBasemap={(basemap) => setMap({ basemap })} onSteepness={(steepness) => setMap({ steepness })}
                        onSteepOpacity={(steepOpacity) => setMap({ steepOpacity })}
                        onCorridorOpacity={(corridorOpacity) => setMap({ corridorOpacity })}
                        onOutlines={(o) => setMap({ outlines: o })} />
            <NotePanel note={choice.note} onNote={(note) => write({ note }, TEXT_DELAY_MS)} onDone={() => void saver.flush()} />
          </div>
        )}

        <footer className="footer">
          <span className="who"><span className="meeting-name">Overlappvalg</span></span>
          <SaveBadge state={save} />
        </footer>
      </aside>
      {helpOpen && <ShortcutHelp presets={session.presets} onClose={() => setHelpOpen(false)} />}
      {summaryOpen && (
        <Summary session={session} onClose={() => setSummaryOpen(false)}
                 onPick={(id) => { go(id); setSummaryOpen(false); setListOpen(false); }} />
      )}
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
