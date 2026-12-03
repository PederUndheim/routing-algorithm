import { CheckIcon } from "./icons";
import type { CorridorInfo } from "./types";

/** The regions in map order (north to south, as the corridor ids run), each
 *  with how many corridors it has; any number can be ticked. */
export function RegionPicker({ index, chosen, onChange }: {
  index: CorridorInfo[]; chosen: string[]; onChange: (regions: string[]) => void;
}) {
  const counts = new Map<string, number>();
  for (const c of index) counts.set(c.region, (counts.get(c.region) ?? 0) + 1);
  const regions = [...counts.keys()];
  const on = new Set(chosen);
  const toggle = (r: string) => onChange(regions.filter((x) => (x === r ? !on.has(x) : on.has(x))));
  const total = chosen.reduce((n, r) => n + (counts.get(r) ?? 0), 0);
  return (
    <div className="region-picker">
      <div className="region-grid">
        {regions.map((r) => (
          <button type="button" key={r} className={`region ${on.has(r) ? "on" : ""}`} aria-pressed={on.has(r)}
                  onClick={() => toggle(r)}>
            <span className="region-check">{on.has(r) && <CheckIcon size={13} />}</span>
            <span className="region-name">{r}</span>
            <span className="region-count">{counts.get(r)}</span>
          </button>
        ))}
      </div>
      <div className="region-foot">
        <span>{chosen.length ? `${chosen.length} valgt · ${total} korridorer` : "Ingen valgt"}</span>
        <span className="region-links">
          {chosen.length < regions.length &&
            <button type="button" className="link" onClick={() => onChange(regions)}>Velg alle</button>}
          {chosen.length > 0 && <button type="button" className="link" onClick={() => onChange([])}>Fjern alle</button>}
        </span>
      </div>
    </div>
  );
}
