import { useEffect, useRef } from "react";
import { ClassDot } from "./panels";
import { CLASS_LABEL, configLabel, isChosen, type Case, type Choice, type Session } from "./types";

export type StatusFilter = "alle" | "todo" | "done" | "none";
const STATUSES: [StatusFilter, string][] = [["alle", "Alle"], ["todo", "Ikke valgt"], ["done", "Valgt"], ["none", "Ingen er gode"]];

export function matches(_c: Case, choice: Choice | undefined, f: StatusFilter): boolean {
  switch (f) {
    case "todo": return !isChosen(choice);
    case "done": return isChosen(choice);
    case "none": return choice?.best === "ingen";
    default: return true;
  }
}

type Props = {
  session: Session;
  shown: Case[];
  currentId: number | null;
  status: StatusFilter;
  onStatus: (s: StatusFilter) => void;
  onMeeting: (id: string) => void;
  onPick: (id: number) => void;
  onSummary: () => void;
};

export function CaseList({ session, shown, currentId, status, onStatus, onMeeting, onPick, onSummary }: Props) {
  const current = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    current.current?.scrollIntoView?.({ block: "center" });
  }, []);
  return (
    <div className="list-panel">
      <div className="filters">
        <div className="seg">
          {session.meetings.map((m) => (
            <button key={m.id} className={m.id === session.meeting ? "on" : ""} onClick={() => onMeeting(m.id)}
                    title={m.built ? `${m.cases} korridorer` : "Ikke klar ennå"}>{m.label}</button>
          ))}
        </div>
        <div className="seg small">
          {STATUSES.map(([v, label]) => (
            <button key={v} className={status === v ? "on" : ""} onClick={() => onStatus(v)}>{label}</button>
          ))}
        </div>
        <div className="list-count">
          <span>Viser {shown.length}</span>
          <button className="mini-btn" onClick={onSummary}>Oppsummering</button>
        </div>
      </div>
      <div className="rows">
        {shown.map((c) => {
          const ch = session.choices[String(c.id)];
          const done = isChosen(ch);
          return (
            <button key={c.id} ref={c.id === currentId ? current : undefined}
                    className={`row ${c.id === currentId ? "current" : ""} ${done ? "done" : ""}`} onClick={() => onPick(c.id)}>
              <span className="row-id">{c.id}</span>
              <span className="row-body">
                <span className="row-top">
                  <span className="row-region"><ClassDot colour={c.colour} /> {CLASS_LABEL[c.colour]} · {Math.round(c.share * 100)} % under lettere</span>
                  {ch?.best === "ingen" ? <span className="state todo">Ingen er gode</span>
                    : done ? <span className="state plan">Valgt</span> : <span className="state todo">Ikke valgt</span>}
                </span>
                <span className="row-tags">
                  {done && ch!.best !== "ingen" && <span className="tag size">{configLabel(ch!.best!, session.presets)}</span>}
                  {ch && ch.ok.filter((k) => k !== ch.best).length > 0 && (
                    <span className="tag agreed">+{ch.ok.filter((k) => k !== ch.best).length} OK</span>
                  )}
                  {ch?.note.trim() && <span className="row-note">{ch.note.trim()}</span>}
                </span>
              </span>
            </button>
          );
        })}
        {!shown.length && <div className="empty">{session.built ? "Ingen korridorer passer filteret." : "Ikke klar ennå."}</div>}
      </div>
    </div>
  );
}
