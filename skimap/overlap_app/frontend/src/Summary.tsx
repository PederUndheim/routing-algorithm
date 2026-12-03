import { ClassDot } from "./panels";
import { configLabel, isChosen, type Session } from "./types";

/** What the choices so far say: which configuration is best and OK where -
 *  the ground for a rule (one everywhere, or a default with exceptions). */
export function Summary({ session, onPick, onClose }: { session: Session; onPick: (id: number) => void; onClose: () => void }) {
  const chosen = session.cases.filter((c) => isChosen(session.choices[String(c.id)]));
  const n = chosen.length;
  const choice = (id: number) => session.choices[String(id)];
  const keys = [...new Set([
    ...session.presets.map((p) => p.key),
    ...chosen.flatMap((c) => [choice(c.id).best!, ...choice(c.id).ok]).filter((k) => k !== "ingen"),
  ])];
  const rows = keys.map((k) => ({
    key: k,
    best: chosen.filter((c) => choice(c.id).best === k).length,
    ok: chosen.filter((c) => choice(c.id).ok.includes(k)).length,
    notOk: chosen.filter((c) => !choice(c.id).ok.includes(k)).map((c) => c.id),
  })).sort((a, b) => b.ok - a.ok || b.best - a.best);
  const pairs: { a: string; b: string; cover: number; rest: number[] }[] = [];
  for (let i = 0; i < keys.length; i++) {
    for (let j = i + 1; j < keys.length; j++) {
      const covered = (id: number) => choice(id).ok.includes(keys[i]) || choice(id).ok.includes(keys[j]);
      pairs.push({ a: keys[i], b: keys[j], cover: chosen.filter((c) => covered(c.id)).length,
                   rest: chosen.filter((c) => !covered(c.id)).map((c) => c.id) });
    }
  }
  pairs.sort((x, y) => y.cover - x.cover);
  const none = chosen.filter((c) => choice(c.id).best === "ingen").map((c) => c.id);
  const bar = (v: number, cls: string) => <span className={`sum-bar ${cls}`} style={{ width: n ? `${(100 * v) / n}%` : 0 }} />;
  const label = (k: string) => configLabel(k, session.presets);

  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal summary" onClick={(e) => e.stopPropagation()}>
        <h2>Oppsummering · {session.meetings.find((m) => m.id === session.meeting)?.label}</h2>
        <p className="lead small">{n} av {session.cases.length} korridorer valgt{none.length > 0 && <> · ingen er gode i {none.join(", ")}</>}</p>
        <table className="sum">
          <thead><tr><th>Regel</th><th>Best</th><th>OK (med best)</th><th>Ikke OK i</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key}>
                <td>{label(r.key)}</td>
                <td className="num"><span className="sum-cell">{bar(r.best, "best")}<b>{r.best}</b></span></td>
                <td className="num"><span className="sum-cell">{bar(r.ok, "ok")}<b>{r.ok}</b> av {n}</span></td>
                <td className="ids">{r.notOk.map((id) => <button key={id} className="id-link" onClick={() => onPick(id)}>{id}</button>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {n > 0 && (
          <>
            <h3>To regler sammen – én som standard, den andre som unntak</h3>
            <table className="sum">
              <thead><tr><th>Regler</th><th>OK i</th><th>Ingen av dem OK i</th></tr></thead>
              <tbody>
                {pairs.slice(0, 5).map((p) => (
                  <tr key={`${p.a}|${p.b}`}>
                    <td>{label(p.a)} + {label(p.b)}</td>
                    <td className="num"><b>{p.cover}</b> av {n}</td>
                    <td className="ids">{p.rest.map((id) => <button key={id} className="id-link" onClick={() => onPick(id)}>{id}</button>)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
        <h3>Per korridor</h3>
        <table className="sum">
          <thead><tr><th>Korridor</th><th>Under lettere</th><th>Best</th><th>Også OK</th><th>Notat</th></tr></thead>
          <tbody>
            {session.cases.map((c) => {
              const ch = choice(c.id);
              return (
                <tr key={c.id} className="click" onClick={() => onPick(c.id)}>
                  <td><ClassDot colour={c.colour} /> <b>{c.id}</b></td>
                  <td className="num">{Math.round(c.share * 100)} %</td>
                  <td>{ch?.best ? label(ch.best) : "–"}</td>
                  <td>{ch ? ch.ok.filter((k) => k !== ch.best).map(label).join(" · ") : ""}</td>
                  <td className="note">{ch?.note ?? ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {session.leftOut.length > 0 && (
          <p className="lead small">Ikke med i kartet (under arbeid i Justering): {session.leftOut.join(" · ")}</p>
        )}
        <button className="primary-btn" onClick={onClose}>Lukk</button>
      </div>
    </div>
  );
}
