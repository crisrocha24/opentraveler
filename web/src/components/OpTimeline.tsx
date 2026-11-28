import type { Operation } from "../types";
import { fmtDuration, opElapsed, setupColor, setupOf, type SetupGroup } from "../setups";

/**
 * Gantt strip of the lot: one block per operation, setup (hatched) then the
 * lot's run time, on a shared time axis. Blocks link to rows by hover and click.
 */
export function OpTimeline(props: {
  ops: Operation[];
  lot: number | null;
  setups: SetupGroup[];
  selectedKey: string | null;
  hoveredKey: string | null;
  onHover: (key: string | null) => void;
  onSelect: (key: string) => void;
}) {
  const lot = props.lot ?? 1;
  const blocks = props.ops.map((o) => ({ o, ...opElapsed(o, lot), g: setupOf(props.setups, o.seq) }));
  const total = blocks.reduce((a, b) => a + b.setup + b.run, 0) || 1;
  // tick spacing: about 6 ticks
  const raw = total / 6;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const ticks: number[] = [];
  for (let t = 0; t <= total + 1e-9; t += step) ticks.push(t);
  let acc = 0;
  return (
    <div className="timeline" aria-label="Lot timeline">
      <div className="tl-head">
        <span className="tl-title">Lot timeline</span>
        <span className="faint">{props.lot ? `lot of ${props.lot}` : "1 part, lot not set"} · setup + lot × max(run, machine)</span>
        <span className="spacer" />
        <span className="tl-total num">{fmtDuration(total)}</span>
      </div>
      <div className="tl-track">
        {blocks.map((b, i) => {
          const key = `op:${b.o.seq}`;
          const left = (acc / total) * 100;
          const w = ((b.setup + b.run) / total) * 100;
          const sw = b.setup + b.run > 0 ? (b.setup / (b.setup + b.run)) * 100 : 0;
          acc += b.setup + b.run;
          const color = b.g ? setupColor(b.g.idx) : "var(--tl-neutral)";
          const cls = ["tl-block", key === props.selectedKey && "sel", key === props.hoveredKey && "hov", !b.o.confidence.ready && "flag"].filter(Boolean).join(" ");
          return (
            <button key={key} className={cls} style={{ left: `${left}%`, width: `${w}%`, ["--c" as string]: color, animationDelay: `${i * 50}ms` }}
              title={`Op ${b.o.seq} ${b.o.work_center_id}\nsetup ${b.setup.toFixed(1)} min + run ${b.run.toFixed(1)} min\n${b.o.description}`}
              onMouseEnter={() => props.onHover(key)} onMouseLeave={() => props.onHover(null)}
              onClick={() => props.onSelect(key)} tabIndex={-1}>
              <span className="tl-setup" style={{ width: `${sw}%` }} />
              <span className="tl-run" />
              {w > 4.5 && <span className="tl-lbl num">{b.o.seq}</span>}
            </button>
          );
        })}
      </div>
      <div className="tl-axis">
        {ticks.map((t) => (
          <span key={t} style={{ left: `${(t / total) * 100}%` }} className="num">{t === 0 ? "0" : t >= 60 ? `${+(t / 60).toFixed(1)} h` : `${+t.toFixed(1)}`}</span>
        ))}
      </div>
      <div className="tl-legend">
        <span><i className="sw setup" />Setup</span>
        <span><i className="sw run" />Run × lot</span>
        {props.setups.map((g) => <span key={g.idx}><i className="sw" style={{ background: setupColor(g.idx) }} />Setup {g.idx + 1} <span className="faint">{g.axisLabel}</span></span>)}
      </div>
    </div>
  );
}
