import { Avatar } from "./Avatar";
import { DoubtIcon, FlagIcon } from "./icons";
import { KAST_COLOUR, KAST_LABEL, SUB_MARK, type CorridorDetail, type Effective, type KastClass, type Step } from "./types";

const Pill = ({ kast, sub, big = false }: { kast: KastClass | null; sub: Step; big?: boolean }) => (
  kast
    ? <span className={`pill ${big ? "big" : ""}`} style={{ ["--kast" as string]: KAST_COLOUR[kast] }}>{KAST_LABEL[kast]}{SUB_MARK[sub]}</span>
    : <span className="pill todo">Ikke vurdert</span>
);

const HOW: Record<string, string> = {
  "auto": "Auto-klassifisert", "møtet": "Avklart i møtet", "ikke avklart": "Ikke avklart ennå", "ingen møte": "Ikke i noe møte",
};

/** Read-only: what the consensus and the meeting's experts said. The class is
 *  here for context; this pass is about the corridor's shape. */
export function InputsColumn({ detail, meetingLabel }: { detail: CorridorDetail | null; meetingLabel: string | null }) {
  return (
    <aside className="experts compact">
      <div className="experts-head">
        <div className="experts-title"><h2>Innspill{meetingLabel ? ` · ${meetingLabel}` : ""}</h2></div>
      </div>
      <div className="expert-cards">
        {!detail ? <div className="empty">Henter …</div> : (
          <>
            <ConsensusCard c={detail.consensus} />
            {detail.experts.map((e) => {
              const note = e.note.trim();
              return (
                <section key={e.id} className="expert">
                  <header>
                    <Avatar user={e} size={30} />
                    <span className="expert-name">{e.name}</span>
                    <Pill kast={e.kast} sub={e.sub} />
                  </header>
                  {e.kast && (e.size !== 0 || e.doubt || e.problematic) && (
                    <div className="expert-tags">
                      {e.size !== 0 && <span className="tag size">{e.size < 0 ? "Mindre korridor" : "Større korridor"}</span>}
                      {e.doubt && <span className="tag doubt"><DoubtIcon /> Usikker</span>}
                      {e.problematic && <span className="tag problem"><FlagIcon /> Problematisk</span>}
                    </div>
                  )}
                  {note ? <p className="expert-note">{note}</p> : e.kast && <p className="expert-note none">Ingen notat</p>}
                </section>
              );
            })}
          </>
        )}
      </div>
    </aside>
  );
}

function ConsensusCard({ c }: { c: Effective }) {
  const work: [string, string][] = [];
  if (c.midpoint) work.push(["Nytt mellompunkt", c.midpointWhere]);
  if (c.endpoint) work.push(["Endre sluttpunkt", c.endpointWhere]);
  if (c.split) {
    const tours = [c.split1Where, c.split2Where].filter(Boolean).join(" / ");
    work.push(["Til to turer", tours]);
  }
  if (c.other) work.push(["Annet", c.otherWhat]);
  if (c.remove) work.push(["Slett", ""]);
  return (
    <section className="expert consensus-card">
      <header>
        <span className="expert-name">Konsensus</span>
        <Pill kast={c.kast} sub={c.sub} />
      </header>
      <div className="consensus-how">{HOW[c.how] ?? c.how}{c.reopened ? " · auto-overstyring" : ""}</div>
      {(c.size !== 0 || c.sizeSplit) && (
        <div className="expert-tags">
          <span className="tag size">
            {c.sizeSplit ? "Mindre/større korridor" : c.size < 0 ? "Mindre korridor" : "Større korridor"}
          </span>
          {c.sizeFrom && c.sizeFrom !== "møtet" && <span className="tag hint">{c.sizeFrom}</span>}
        </div>
      )}
      {work.length > 0 && (
        <ul className="work">
          {work.map(([what, where]) => <li key={what}><b>{what}</b>{where && <> – {where}</>}</li>)}
        </ul>
      )}
      {c.note.trim() && <p className="expert-note">{c.note.trim()}</p>}
      {!work.length && !c.note.trim() && c.size === 0 && !c.sizeSplit && <p className="expert-note none">Ingen merknad om formen</p>}
    </section>
  );
}
