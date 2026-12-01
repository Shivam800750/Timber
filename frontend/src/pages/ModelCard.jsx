import { useEffect, useState } from "react";
import { api } from "../api.js";

const pc = (x) => `${(x * 100).toFixed(1)}%`;

function Fairness({ attr, data }) {
  const di = data.disparate_impact_ratio;
  const ok = di >= 0.8; // four-fifths rule
  return (
    <section className="card">
      <div className="row between"><h2>Fairness by {attr}</h2>
        <span className={`pill ${ok ? "approved" : "declined"}`}>{ok ? "Within the four-fifths rule" : "Below the four-fifths rule"}</span></div>
      <p className="fine">Disparate impact ratio {di} (lowest approval rate divided by highest). Below 0.8 is the conventional flag. Approval-rate gap {pc(data.approval_rate_gap)}.</p>
      <div className="scroll"><table>
        <thead><tr><th>Group</th><th>Tested</th><th>Approval rate</th><th>Actual default rate</th><th>Wrongly declined</th><th>Wrongly approved</th></tr></thead>
        <tbody>{Object.entries(data.groups).map(([g, v]) => (
          <tr key={g}><td>{g}</td><td>{v.n}</td><td>{pc(v.approval_rate)}</td><td>{pc(v.actual_default_rate)}</td><td>{pc(v.false_decline_rate)}</td><td>{pc(v.false_approve_rate)}</td></tr>))}
        </tbody></table></div>
    </section>
  );
}

export default function ModelCard() {
  const [c, setC] = useState(null);
  const [inv, setInv] = useState([]);
  const [err, setErr] = useState("");
  useEffect(() => {
    api.modelCard().then(setC).catch((e) => setErr(e.message));
    api.inventory().then(setInv).catch(() => {});
  }, []);
  return (
    <>
      <h1>Model card</h1>
      {err && <p className="err" role="alert">{err}</p>}
      {inv.length > 0 && (
        <section className="card">
          <h2>AI inventory</h2>
          <div className="scroll"><table>
            <thead><tr><th>System</th><th>Tier</th><th>Customer facing</th><th>Engine</th><th>Version</th><th>How it is explained</th></tr></thead>
            <tbody>{inv.map((s) => (<tr key={s.system}><td>{s.system}</td><td>{s.tier}</td><td>{s.customer_facing ? "Yes" : "No"}</td><td>{s.engine}</td><td>{s.version}</td><td>{s.explanation_method}</td></tr>))}</tbody>
          </table></div>
        </section>
      )}
      {c && (<>
        <div className="grid3">
          <div className="card"><h2>Discrimination</h2><div className="big">{c.test.auc}</div><p className="fine">AUC on {c.test.n} held-out applications. 0.5 is a coin toss, 1.0 is perfect.</p></div>
          <div className="card"><h2>Calibration</h2><div className="big">{c.test.brier}</div><p className="fine">Brier score, lower is better. The predicted risk means what it says, so a cutoff is defensible.</p></div>
          <div className="card"><h2>Counterfactual</h2><div className="big">{c.counterfactual.decision_flips}</div><p className="fine">Decision changes across {c.counterfactual.pairs_tested} pairs where only a protected attribute was altered.</p></div>
        </div>
        <section className="card">
          <h2>Candidates considered</h2>
          <div className="scroll"><table>
            <thead><tr><th>Model</th><th>Cross-validated AUC</th><th>Train AUC</th><th>Test AUC</th><th>Overfit gap</th><th></th></tr></thead>
            <tbody>{Object.entries(c.candidates).map(([n, v]) => (
              <tr key={n}><td>{n}</td><td>{v.cv_auc_mean} ± {v.cv_auc_std}</td><td>{v.train_auc}</td><td>{v.test_auc}</td><td>{v.overfit_gap}</td>
                <td>{n === c.selected_model && <span className="pill approved">Selected</span>}</td></tr>))}
            </tbody></table></div>
          <p className="fine">Chosen on cross-validated AUC, then calibrated. The overfit gap is train minus test AUC: a large gap means the model memorised its training data.</p>
        </section>
        {Object.entries(c.fairness).map(([attr, data]) => <Fairness key={attr} attr={attr} data={data} />)}
        <section className="card">
          <h2>Details</h2>
          <dl className="dl">
            <div><dt>Model version</dt><dd>{c.model_version}</dd></div>
            <div><dt>Data version</dt><dd>{c.data_version}</dd></div>
            <div><dt>Trained</dt><dd>{new Date(c.trained_at).toLocaleString()}</dd></div>
            <div><dt>Training rows</dt><dd>{c.rows.toLocaleString()}</dd></div>
            <div><dt>Decline cutoff</dt><dd>{pc(c.cutoff)} predicted default risk</dd></div>
            <div><dt>Features used</dt><dd>{c.features.length}</dd></div>
            <div><dt>Excluded attributes</dt><dd>{c.protected_attributes_excluded.join(", ")}</dd></div>
          </dl>
          <p className="fine">Protected attributes exist in the training data for fairness testing only. They are never model inputs, which is why the counterfactual flip count above is zero rather than merely small.</p>
        </section>
      </>)}
    </>
  );
}
