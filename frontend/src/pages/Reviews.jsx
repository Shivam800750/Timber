import { useEffect, useState } from "react";
import { api, inr } from "../api.js";
import { useAuth } from "../App.jsx";
import { DocumentCard, Evidence } from "../components/Docs.jsx";

const MIN_NOTE = 30;
const REASON = { customer_request: "Customer asked", borderline: "Close to the cutoff",
                 document_mismatch: "Documents don’t match", document_flagged: "Suspicious document" };
const pct = (x) => `${(x * 100).toFixed(1)}%`;
const ago = (t) => {
  if (!t) return "";
  const m = Math.round((Date.now() - new Date(t)) / 60000);
  return m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
};

function Stats({ s }) {
  return (
    <>
      <div className="grid3">
        <div className="card"><h2>Waiting</h2><div className="big">{s.pending}</div>
          <p className="fine">{s.pending_customer_requests} asked for by customers.
            {s.oldest_pending && <> Oldest {ago(s.oldest_pending)}.</>}</p></div>
        <div className="card"><h2>Reviewed</h2><div className="big">{s.reviewed}</div>
          <p className="fine">{pct(s.overturn_rate)} overturned. Declines within {pct(s.borderline_margin)} of the
            cutoff come here automatically.</p></div>
        <div className="card"><h2>Reviewers</h2>
          {s.by_reviewer.length === 0 ? <p className="fine">No reviews yet.</p> : (
            <ul className="plain">{s.by_reviewer.map((r) => (
              <li key={r.reviewer}>{r.reviewer}: {r.reviews} reviewed, {pct(r.overturn_rate)} overturned
                {r.median_seconds != null && <span className="fine">, median {Math.round(r.median_seconds)}s</span>}</li>))}
            </ul>)}
        </div>
      </div>
      {s.flags.map((f) => <p key={f} className="note" role="status"><b>Check this:</b> {f}</p>)}
    </>
  );
}

function Case({ id, onDone }) {
  const { user } = useAuth();
  const [c, setC] = useState(null);
  const [action, setAction] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => api.reviewCase(id).then(setC).catch((e) => setErr(e.message));
  useEffect(() => { setC(null); setAction(""); setNote(""); setErr(""); load(); }, [id]);
  if (!c) return <section className="card">{err ? <p className="err">{err}</p> : <p>Loading…</p>}</section>;

  const mine = c.claimed_by_id === user.id;
  const run = async (fn) => {
    setErr(""); setBusy(true);
    try { await fn(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const d = c.decision;
  const a = c.applicant;
  const facts = [
    ["Loan requested", `${inr(a.loan_amount)} over ${a.tenure_months} months`],
    ["Monthly income", inr(a.monthly_income)],
    ["Other monthly EMIs", inr(a.existing_emi)],
    ["Proposed EMI", inr(d.emi)],
    ["Card balance / limit", `${inr(a.card_balance)} of ${inr(a.card_limit)}`],
    ["Credit history", `${a.credit_history_months} months`],
    ["Late payments, 24 months", a.num_late_payments_24m],
    ["Credit applications, 6 months", a.num_enquiries_6m],
  ];

  return (
    <section className="card">
      <h2>Application #{c.id} <span className="pill">{REASON[c.reason] || c.reason}</span></h2>
      <p className="fine" style={{ marginTop: 0 }}>Sent for review {ago(c.requested_at)}.</p>

      <h3>The application</h3>
      <dl className="dl">{facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>

      {c.documents?.length > 0 && (
        <>
          <h3>Documents</h3>
          <Evidence ev={c.evidence} staff />
          {c.documents.map((d) => <DocumentCard key={d.id} doc={d} showFile />)}
          <p className="fine">Figures were read only from visible text, and each one is quoted from the document.
            Opening a PDF is recorded in the audit trail.</p>
        </>)}

      <details className="why" style={{ marginTop: "1rem" }}>
        <summary>The model’s assessment</summary>
        <p className="fine">Read the application and form your own view first. People who see a model’s answer
          before looking at the evidence tend to agree with it.</p>
        {d.probability != null && (
          <p>Assessed risk <b>{pct(d.probability)}</b> against a cutoff of <b>{pct(d.cutoff)}</b>,
            {" "}{d.probability - d.cutoff < 0.05 ? "a narrow margin" : "a clear margin"}.</p>)}
        {d.reasons.map((r, i) => (
          <div className="f" key={r.key} style={{ "--i": i }}>
            <div className="t"><span>{r.label}</span><span>{r.impact_pct}%</span></div>
            <div className="bar"><i style={{ "--w": `${r.impact_pct}%` }} /></div>
          </div>))}
        <p className="letter">{d.letter}</p>
      </details>

      {c.own_application ? (
        <p className="err">This is your own application. Someone else has to review it.</p>
      ) : c.claimed_by_id && !mine ? (
        <p className="fine">{c.claimed_by} is working on this one.</p>
      ) : !mine ? (
        <button className="btn" disabled={busy} onClick={() => run(async () => { await api.claimReview(c.id); await load(); onDone(); })}>
          Take this case</button>
      ) : (
        <>
          <h3>Your decision</h3>
          <div className="row" role="radiogroup" aria-label="Decision">
            <button className="chip" aria-pressed={action === "uphold"} onClick={() => setAction("uphold")}>
              {c.outcome === "approved" ? "Keep the approval" : "Keep the decline"}</button>
            <button className="chip" aria-pressed={action === "overturn"} onClick={() => setAction("overturn")}>
              {c.outcome === "approved" ? "Overturn and decline" : "Overturn and approve"}</button>
          </div>
          <label htmlFor="note">Your reasoning. The customer will read this.</label>
          <textarea id="note" rows={4} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000}
                    placeholder="What you checked, and why you reached this decision." />
          <p className="fine">{note.trim().length < MIN_NOTE
            ? `${MIN_NOTE - note.trim().length} more characters needed.` : "Ready to submit."}</p>
          <div className="row">
            <button className="btn" disabled={busy || !action || note.trim().length < MIN_NOTE}
                    onClick={() => run(async () => { await api.decideReview(c.id, action, note); onDone(true); })}>
              {(action === "overturn") === (c.outcome === "declined") ? "Approve the application" : "Decline the application"}</button>
            <button className="ghost" disabled={busy}
                    onClick={() => run(async () => { await api.releaseReview(c.id); await load(); onDone(); })}>
              Put back in the queue</button>
          </div>
        </>
      )}
      {err && <p className="err" role="alert">{err}</p>}
    </section>
  );
}

export default function Reviews() {
  const [stats, setStats] = useState(null);
  const [queue, setQueue] = useState([]);
  const [history, setHistory] = useState([]);
  const [open, setOpen] = useState(null);
  const [done, setDone] = useState("");
  const load = () => {
    api.reviewStats().then(setStats); api.reviewQueue().then(setQueue); api.reviewHistory().then(setHistory);
  };
  useEffect(load, []);
  const onDone = (decided) => {
    load();
    if (decided) { setDone(`Application #${open} decided. The customer can see your note now.`); setOpen(null); }
  };

  return (
    <>
      <h1>Decision reviews</h1>
      {stats && <Stats s={stats} />}
      {done && <p className="rule y" role="status">{done}</p>}
      <div className="grid2">
        <section className="card">
          <h2>Queue</h2>
          {queue.length === 0 ? <p className="fine">Nothing waiting. Declines that customers question, or that
            the model only just declined, will appear here.</p> : (
            <ul className="list">{queue.map((q) => (
              <li key={q.id}>
                <button className="linky" onClick={() => { setDone(""); setOpen(q.id); }}>
                  #{q.id}: {inr(q.amount)} over {q.tenure} months</button>
                <span className="fine">{REASON[q.reason]}{q.claimed_by ? `, with ${q.claimed_by}` : ""}</span>
              </li>))}
            </ul>)}
        </section>
        {open ? <Case id={open} onDone={onDone} /> :
          <section className="card"><p className="fine">Choose an application from the queue.</p></section>}
      </div>
      <section className="card">
        <h2>Recent reviews</h2>
        {history.length === 0 ? <p className="fine">None yet.</p> : (
          <div className="scroll"><table>
            <thead><tr><th>When</th><th>Application</th><th>Reviewer</th><th>Decision</th><th>Time spent</th><th>Note</th></tr></thead>
            <tbody>{history.map((h) => (
              <tr key={h.id}><td>{new Date(h.at).toLocaleString()}</td><td>#{h.application_id}</td><td>{h.reviewer}</td>
                <td><span className={`pill ${h.outcome_after}`}>{h.action === "overturn" ? "Overturned" : "Upheld"}</span></td>
                <td>{h.seconds_spent != null ? `${Math.round(h.seconds_spent)}s` : "—"}</td><td>{h.note}</td></tr>))}
            </tbody></table></div>)}
      </section>
    </>
  );
}
