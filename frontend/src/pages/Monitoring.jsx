import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Columns, LineChart, PsiBars, StatusBadge } from "../components/Charts.jsx";

const SERIES_1 = "#257de0";  // categorical slot 1
const SERIES_2 = "#f47230";  // categorical slot 2
const RANGES = [[7, "Last 7 days"], [30, "Last 30 days"], [90, "Last 90 days"]];
const pct = (v) => (v == null ? "–" : `${(v * 100).toFixed(1)}%`);
const VERDICT = {
  stable: "Recent applicants look like the people the model was trained on. Its measured accuracy should still hold.",
  watch: "Some features have moved. The model’s accuracy figures may be drifting out of date; keep an eye on them.",
  shifted: "Recent applicants differ from the training data. The model’s accuracy was measured on a different population, so re-validate or retrain before relying on it.",
  insufficient: "Too few applications in this period to judge. Drift figures below are shown but shouldn’t be acted on.",
};

export default function Monitoring() {
  const [days, setDays] = useState(30);
  const [r, setR] = useState(null);
  const [loading, setLoading] = useState(false);
  const [feature, setFeature] = useState(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    setLoading(true); setErr("");
    api.monitoring(days).then((x) => { setR(x); setFeature((f) => f || x.drift.features[0]?.feature); })
      .catch((e) => setErr(e.message)).finally(() => setLoading(false));
  }, [days]);

  const sel = r?.drift.features.find((f) => f.feature === feature);
  return (
    <>
      <h1>Monitoring</h1>
      <div className="row" role="group" aria-label="Time range" style={{ marginTop: 0 }}>
        {RANGES.map(([d, l]) => (
          <button key={d} className="chip" aria-pressed={days === d} onClick={() => setDays(d)}>{l}</button>))}
      </div>
      {err && <p className="err" role="alert">{err}</p>}
      {r && (
        <div style={{ opacity: loading ? 0.55 : 1, transition: "opacity .2s" }}>
          <div className="grid3" style={{ marginTop: "1rem" }}>
            <div className="card stat">
              <span className="stat-label">Applications</span>
              <span className="stat-value">{r.applications.toLocaleString("en-IN")}</span>
              <span className="fine">{r.simulated_applications > 0 ? `${r.simulated_applications} simulated for the demo. ` : ""}
                {r.decline_rate != null && `${pct(r.decline_rate)} declined.`}</span>
            </div>
            <div className="card stat">
              <span className="stat-label">Applicant drift</span>
              <span className="stat-value small"><StatusBadge status={r.drift.status} /></span>
              <span className="fine">Based on {r.drift.sample} applications against {r.drift.reference}.</span>
            </div>
            <div className="card stat">
              <span className="stat-label">Human reviews</span>
              <span className="stat-value">{r.reviews.count}</span>
              <span className="fine">{r.reviews.overturn_rate != null ? `${pct(r.reviews.overturn_rate)} overturned. ` : ""}
                {r.wrong_answer_flags} answers flagged as wrong.</span>
            </div>
          </div>

          <section className="card">
            <h2>Are applicants still like the training data?</h2>
            <p>{VERDICT[r.drift.status]}</p>
            <p className="fine">Population stability index for each input the model uses. Below {r.drift.thresholds.stable} is
              stable, up to {r.drift.thresholds.watch} is worth watching, above that is a real shift. Select a feature to
              compare its distribution.</p>
            <PsiBars features={r.drift.features} thresholds={r.drift.thresholds} selected={feature} onSelect={setFeature} />
          </section>

          {sel && (
            <section className="card">
              <div className="row between"><h2>{sel.label}: training data and recent applicants</h2><StatusBadge status={sel.status} /></div>
              <Columns label={`${sel.label} distribution`} categories={sel.bins} format={pct}
                       series={[{ name: "Training data", color: SERIES_1, values: sel.expected },
                                { name: `Last ${days} days`, color: SERIES_2, values: sel.actual }]} />
            </section>)}

          <section className="card">
            <h2>Decisions over time</h2>
            <LineChart label="Decline rate and average assessed risk by day" data={r.series}
                       series={[{ key: "decline_rate", name: "Declined", color: SERIES_1 },
                                { key: "mean_risk", name: "Average assessed risk", color: SERIES_2 }]} />
            <h3>Applications per day</h3>
            <Columns label="Applications per day" categories={r.series.map((d) => d.date.slice(5))}
                     series={[{ name: "Applications", color: SERIES_1, values: r.series.map((d) => d.applications) }]}
                     height={150} />
          </section>

          <section className="card">
            <h2>Assistant over time</h2>
            {r.answers === 0 ? <p className="fine">No questions asked in this period.</p> : (
              <LineChart label="Share of assistant answers withheld or declined by day" data={r.series}
                         series={[{ key: "withheld_rate", name: "Withheld by the checks", color: SERIES_1 },
                                  { key: "declined_rate", name: "Declined or out of scope", color: SERIES_2 }]} />)}
            <p className="fine">A rise in withheld answers means the AI is drafting things the checks won’t confirm.
              A rise in declines can mean customers are asking about topics the policy library doesn’t cover.</p>
          </section>
        </div>)}
      {!r && !err && <p>Loading…</p>}
    </>
  );
}
