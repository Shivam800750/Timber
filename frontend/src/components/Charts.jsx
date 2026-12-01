/* Small hand-built SVG charts. Rules they follow (see the dataviz method): thin marks, 2px lines, bars capped at
   24px with a 4px rounded data end, hairline grid, text in text colours (never the series colour), a legend for
   two or more series, a hover readout on every chart, and a table view so nothing depends on hovering. */
import { useRef, useState } from "react";

const pct = (v) => (v == null ? "–" : `${(v * 100).toFixed(1)}%`);

function niceMax(v) {
  if (!v || v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((m) => m >= v);
}

function Tooltip({ tip }) {
  if (!tip) return null;
  return (
    <div className="viz-tip" style={{ left: tip.x, top: tip.y }} role="status">
      {tip.title && <div className="viz-tip-title">{tip.title}</div>}
      {tip.rows.map((r) => (
        <div key={r.name} className="viz-tip-row">
          {r.color && <i style={{ background: r.color }} className={r.shape === "rect" ? "rect" : ""} />}
          <b>{r.value}</b><span>{r.name}</span>
        </div>))}
    </div>
  );
}

export function Legend({ items, shape = "line" }) {
  if (items.length < 2) return null;
  return (
    <div className="viz-legend">{items.map((s) => (
      <span key={s.name}><i style={{ background: s.color }} className={shape} />{s.name}</span>))}
    </div>
  );
}

export function TableView({ caption, columns, rows }) {
  return (
    <details className="viz-table">
      <summary>Show as a table</summary>
      <div className="scroll"><table>
        <caption className="sr-only">{caption}</caption>
        <thead><tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{v}</td>)}</tr>)}</tbody>
      </table></div>
    </details>
  );
}

/* Several series over time on one shared axis. Gaps (null) are drawn as breaks, not zeros. */
export function LineChart({ data, series, format = pct, height = 200, label }) {
  const W = 640, H = height, L = 44, R = 16, T = 10, B = 26;
  const ref = useRef(null);
  const [hover, setHover] = useState(null);
  const n = data.length;
  const max = niceMax(Math.max(0, ...data.flatMap((d) => series.map((s) => d[s.key] ?? 0))));
  const x = (i) => L + (n <= 1 ? 0 : (i * (W - L - R)) / (n - 1));
  const y = (v) => T + (1 - v / max) * (H - T - B);
  const ticks = [0, max / 2, max];
  const every = Math.max(1, Math.ceil(n / 6));
  const path = (key) => data.reduce((acc, d, i) => {
    const v = d[key];
    if (v == null) return { d: acc.d, open: false };
    return { d: acc.d + `${acc.open ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`, open: true };
  }, { d: "", open: false }).d;

  const move = (e) => {
    const box = ref.current.getBoundingClientRect();
    const px = ((e.clientX - box.left) / box.width) * W;
    const i = Math.max(0, Math.min(n - 1, Math.round(((px - L) / (W - L - R)) * (n - 1))));
    setHover({ i, left: (x(i) / W) * box.width });
  };
  const d = hover && data[hover.i];
  return (
    <div className="viz" aria-label={label}>
      <Legend items={series} />
      <div className="viz-plot">
        <svg ref={ref} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label}
             onPointerMove={move} onPointerLeave={() => setHover(null)}>
          {ticks.map((t) => (
            <g key={t}><line x1={L} x2={W - R} y1={y(t)} y2={y(t)} className="viz-grid" />
              <text x={L - 6} y={y(t) + 4} textAnchor="end" className="viz-axis">{format(t)}</text></g>))}
          {data.map((p, i) => i % every === 0 && (
            <text key={p.date} x={x(i)} y={H - 6} textAnchor="middle" className="viz-axis">{p.date.slice(5)}</text>))}
          {series.map((s) => <path key={s.key} d={path(s.key)} fill="none" stroke={s.color} strokeWidth="2"
                                   strokeLinejoin="round" strokeLinecap="round" />)}
          {hover && <line x1={x(hover.i)} x2={x(hover.i)} y1={T} y2={H - B} className="viz-cross" />}
          {hover && series.map((s) => d[s.key] != null && (
            <circle key={s.key} cx={x(hover.i)} cy={y(d[s.key])} r="4" fill={s.color} stroke="#fff" strokeWidth="2" />))}
        </svg>
        {hover && <Tooltip tip={{ x: hover.left, y: 0, title: d.date,
          rows: series.map((s) => ({ name: s.name, value: d[s.key] == null ? "no data" : format(d[s.key]), color: s.color })) }} />}
      </div>
      <TableView caption={label} columns={["Date", ...series.map((s) => s.name)]}
                 rows={data.map((p) => [p.date, ...series.map((s) => (p[s.key] == null ? "–" : format(p[s.key])))])} />
    </div>
  );
}

function barPath(x, y, w, h, vertical = true) {
  // Rounded at the data end (4px), square at the baseline.
  const r = Math.min(4, w / 2, h);
  if (h <= 0) return "";
  if (vertical) return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x}Z`;
}

/* Columns: one or two series per category, side by side with a 2px gap. */
export function Columns({ categories, series, format = (v) => v, height = 200, label, shareAxis = true }) {
  const W = 640, H = height, L = 44, R = 8, T = 10, B = 30;
  const ref = useRef(null);
  const [tip, setTip] = useState(null);
  const max = niceMax(Math.max(0, ...series.flatMap((s) => s.values)));
  const band = (W - L - R) / categories.length;
  const barW = Math.min(24, (band * 0.7 - 2 * (series.length - 1)) / series.length);
  const group = series.length * barW + 2 * (series.length - 1);
  const y = (v) => T + (1 - v / max) * (H - T - B);
  const every = Math.max(1, Math.ceil(categories.length / 10));
  const show = (e, ci) => {
    const box = ref.current.getBoundingClientRect();
    const cx = L + band * ci + band / 2;
    setTip({ x: (cx / W) * box.width, y: 0, title: categories[ci],
             rows: series.map((s) => ({ name: s.name, value: format(s.values[ci]), color: s.color, shape: "rect" })) });
  };
  return (
    <div className="viz" aria-label={label}>
      <Legend items={series} shape="rect" />
      <div className="viz-plot">
        <svg ref={ref} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} onPointerLeave={() => setTip(null)}>
          {[0, max / 2, max].map((t) => (
            <g key={t}><line x1={L} x2={W - R} y1={y(t)} y2={y(t)} className="viz-grid" />
              <text x={L - 6} y={y(t) + 4} textAnchor="end" className="viz-axis">{format(t)}</text></g>))}
          {categories.map((c, ci) => {
            const x0 = L + band * ci + (band - group) / 2;
            return (
              <g key={c} className="viz-hit" tabIndex={0} onPointerMove={(e) => show(e, ci)} onFocus={(e) => show(e, ci)}
                 onBlur={() => setTip(null)} aria-label={`${c}: ${series.map((s) => `${s.name} ${format(s.values[ci])}`).join(", ")}`}>
                <rect x={L + band * ci} y={T} width={band} height={H - T - B} fill="transparent" />
                {series.map((s, si) => {
                  const v = s.values[ci];
                  const top = y(v);
                  return <path key={s.name} d={barPath(x0 + si * (barW + 2), top, barW, y(0) - top)} fill={s.color} />;
                })}
                {ci % every === 0 && <text x={L + band * ci + band / 2} y={H - 10} textAnchor="middle" className="viz-axis">{c}</text>}
              </g>);
          })}
        </svg>
        <Tooltip tip={tip} />
      </div>
      <TableView caption={label} columns={["", ...series.map((s) => s.name)]}
                 rows={categories.map((c, ci) => [c, ...series.map((s) => format(s.values[ci]))])} />
    </div>
  );
}

const STATUS = {
  stable: { color: "#0aac23", label: "Stable", icon: "M3 8.5l3 3 7-7" },
  watch: { color: "#fbb315", label: "Watch", icon: "M8 2l6.5 12h-13z" },
  shifted: { color: "#dc3c3d", label: "Shifted", icon: "M5 1h6l4 4v6l-4 4H5l-4-4V5z" },
  insufficient: { color: "#8a94a8", label: "Not enough data", icon: "M2 8h12" },
};

/** A status is never colour alone: always an icon and a word. */
export function StatusBadge({ status }) {
  const s = STATUS[status] || STATUS.insufficient;
  return (
    <span className="viz-status">
      <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
        <path d={s.icon} fill={status === "stable" || status === "insufficient" ? "none" : s.color}
              stroke={s.color} strokeWidth={status === "stable" || status === "insufficient" ? 2.2 : 0} strokeLinecap="round" strokeLinejoin="round" />
      </svg>{s.label}
    </span>
  );
}

/* One horizontal bar per feature: how far recent applicants have moved from the training data. */
export function PsiBars({ features, thresholds, selected, onSelect }) {
  const W = 640, rowH = 30, L = 150, R = 110, T = 22;
  const H = T + features.length * rowH + 6;
  const max = Math.max(0.3, ...features.map((f) => f.psi)) * 1.05;
  const x = (v) => L + (v / max) * (W - L - R);
  const [tip, setTip] = useState(null);
  const ref = useRef(null);
  return (
    <div className="viz">
      <div className="viz-plot">
        <svg ref={ref} viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Population stability index by feature"
             onPointerLeave={() => setTip(null)}>
          {[["watch", thresholds.stable], ["shifted", thresholds.watch]].map(([k, t], i) => {
            // When one feature's drift is large the two threshold lines sit close together; push their labels
            // apart (left one leftwards, right one rightwards) so they never print on top of each other.
            const tight = x(thresholds.watch) - x(thresholds.stable) < 40;
            const anchor = !tight ? "middle" : i === 0 ? "end" : "start";
            const dx = !tight ? 0 : i === 0 ? -3 : 3;
            return (
              <g key={k}><line x1={x(t)} x2={x(t)} y1={T - 4} y2={H - 4} className="viz-grid" />
                <text x={x(t) + dx} y={T - 9} textAnchor={anchor} className="viz-axis">{t.toFixed(2)}</text></g>);
          })}
          <line x1={L} x2={L} y1={T - 4} y2={H - 4} className="viz-baseline" />
          {features.map((f, i) => {
            const yy = T + i * rowH;
            const s = STATUS[f.status];
            const act = () => onSelect(f.feature);
            return (
              <g key={f.feature} className={`viz-hit${selected === f.feature ? " on" : ""}`} tabIndex={0} role="button"
                 aria-pressed={selected === f.feature} aria-label={`${f.label}: PSI ${f.psi}, ${s.label}`}
                 onClick={act} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), act())}
                 onPointerMove={() => {
                   const box = ref.current.getBoundingClientRect();
                   setTip({ x: (x(f.psi) / W) * box.width, y: ((yy - 6) / H) * box.height, title: f.label,
                            rows: [{ name: "stability index", value: f.psi.toFixed(3) }, { name: "", value: s.label }] });
                 }}>
                <rect x={0} y={yy} width={W} height={rowH} fill="transparent" />
                {selected === f.feature && <rect x={0} y={yy + 2} width={W} height={rowH - 4} rx="4" className="viz-row-on" />}
                <text x={L - 10} y={yy + rowH / 2 + 4} textAnchor="end" className="viz-label">{f.label}</text>
                <path d={barPath(L, yy + 8, Math.max(2, x(f.psi) - L), 14, false)} fill={s.color} />
                <text x={x(f.psi) + 8} y={yy + rowH / 2 + 4} className="viz-value">{f.psi.toFixed(3)}</text>
              </g>);
          })}
        </svg>
        <Tooltip tip={tip} />
      </div>
      <TableView caption="Population stability index by feature" columns={["Feature", "Stability index", "Status"]}
                 rows={features.map((f) => [f.label, f.psi.toFixed(3), STATUS[f.status].label])} />
    </div>
  );
}
