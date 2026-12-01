import { useEffect, useState } from "react";
import { api, inr } from "../api.js";
import { useAuth } from "../App.jsx";

const MIN_NOTE = 30;
const SEV = { high: "declined", medium: "", low: "approved" };
const STATUS = { open: "Open", escalated: "Escalated", str_drafted: "Report drafted", str_approved: "Report approved",
                 closed: "Closed" };
const FILTERS = [["active", "Active"], ["closed", "Closed"], ["str_approved", "Reports approved"], ["", "All"]];
const when = (t) => new Date(t).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const FACT = {
  count: "Number", total: "Total", smallest: "Smallest", largest: "Largest", from: "From", to: "To", level: "Level",
  received: "Received", received_from: "From", received_on: "On", sent_out: "Sent on", share_pct: "Share sent on (%)",
  payees: "Payees", hours: "Within (hours)", amount: "Amount", typical: "Usual payment (median)", multiple: "Times usual",
  on: "On", history: "Payments compared", minutes: "Within (minutes)",
};
const money = new Set(["total", "smallest", "largest", "level", "received", "sent_out", "amount", "typical"]);

function Txns({ rows, highlight = false }) {
  return (
    <div className="scroll"><table>
      <thead><tr><th>Ref</th><th>When</th><th>In / out</th><th>Amount</th><th>Channel</th><th>Counterparty</th><th>Memo</th></tr></thead>
      <tbody>{rows.map((t) => (
        <tr key={t.ref} className={highlight && t.cited ? "cited" : ""}>
          <td>{t.ref}</td><td>{when(t.ts)}</td><td>{t.direction === "credit" ? "In" : "Out"}</td>
          <td>{inr(t.amount)}</td><td>{t.channel}{t.device_new ? " · new device" : ""}</td>
          <td>{t.counterparty}</td><td className="fine">{t.memo}</td></tr>))}
      </tbody></table></div>
  );
}

function Alert({ id, onChange }) {
  const { user } = useAuth();
  const [a, setA] = useState(null);
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => api.fraudAlert(id).then(setA).catch((e) => setErr(e.message));
  useEffect(() => { setA(null); setNote(""); setErr(""); load(); }, [id]);
  if (!a) return <section className="card">{err ? <p className="err">{err}</p> : <p>Loading…</p>}</section>;

  const run = async (fn) => {
    setErr(""); setBusy(true);
    try { await fn(); await load(); onChange(); setNote(""); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const mine = a.assigned_to_id === user.id;
  const live = a.status === "open" || a.status === "escalated";
  const download = () => {
    const url = URL.createObjectURL(new Blob([a.str_draft], { type: "text/plain" }));
    Object.assign(document.createElement("a"), { href: url, download: `STR-draft-alert-${a.id}.txt` }).click();
    URL.revokeObjectURL(url);
  };

  return (
    <section className="card">
      <h2>Alert #{a.id} <span className={`pill ${SEV[a.severity]}`}>{a.severity}</span> <span className="pill">{STATUS[a.status]}</span></h2>
      <p className="fine" style={{ marginTop: 0 }}>{a.customer} · {a.customer_email} · raised {when(a.created_at)}</p>

      <h3>{a.title}</h3>
      <p className="fine" style={{ marginTop: 0 }}>This rule fires on {a.rule_description}.</p>
      <div className={`rule ${a.faithful ? "y" : "n"}`}>{a.faithful
        ? "Re-run on the cited transactions just now: the rule still fires on them."
        : "Re-run on the cited transactions just now: the rule no longer fires. Treat this alert with care."}</div>
      <dl className="dl">{Object.entries(a.facts).map(([k, v]) => (
        <div key={k}><dt>{FACT[k] || k}</dt><dd>{money.has(k) ? inr(v) : String(v)}</dd></div>))}</dl>

      <h3>The transactions behind it</h3>
      <Txns rows={a.cited} />
      {a.findings.length > 0 && (
        <div className="finding" role="alert">
          <b>A payment memo tries to give instructions.</b> Memos are written by whoever sent the money. This one was
          never shown to the AI and changes nothing, but it may be worth noting in the case.
          <ul className="plain">{a.findings.map((f) => <li key={f.ref}>{f.ref}: “{f.memo}”</li>)}</ul>
        </div>)}

      <details className="why" style={{ marginTop: "1rem" }}>
        <summary>Drafted summary</summary>
        <p className="fine">{a.narrative_source === "ai_verified"
          ? "Reworded by AI, then checked: every figure, date and reference in it appears in the facts above."
          : "Written from the facts above by a fixed template, with no AI involved."}</p>
        <p className="letter">{a.narrative}</p>
      </details>
      <details className="why">
        <summary>Recent activity on this account ({a.recent.length})</summary>
        <Txns rows={a.recent} highlight />
      </details>

      {a.str_draft && (
        <>
          <h3>Suspicious transaction report</h3>
          <pre className="letter str">{a.str_draft}</pre>
          <div className="row">
            <button className="ghost" onClick={download}>Download the draft</button>
            {a.status === "str_drafted" && user.role === "admin" && a.str_drafted_by_id !== user.id && (
              <button className="btn" disabled={busy} onClick={() => run(() => api.fraudAct(a.id, "approve_str", ""))}>
                Approve the report</button>)}
          </div>
          <p className="fine">{a.status === "str_approved"
            ? `Drafted by ${a.str_drafted_by}, approved by ${a.str_approved_by}. Filing with FIU-IND happens outside this prototype.`
            : `Drafted by ${a.str_drafted_by}. A different admin has to approve it.`}</p>
        </>)}

      {live && (!a.assigned_to_id ? (
        <button className="btn" disabled={busy} onClick={() => run(() => api.fraudClaim(a.id))}>Take this alert</button>
      ) : !mine ? <p className="fine">{a.assigned_to} is working on this one.</p> : (
        <>
          <h3>Your decision</h3>
          <label htmlFor="fn">Your reasoning</label>
          <textarea id="fn" rows={3} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000}
                    placeholder="What you checked, and what you concluded." />
          <p className="fine">Closing needs at least {MIN_NOTE} characters. The customer is never told about this alert.</p>
          <div className="row">
            <button className="ghost" disabled={busy || note.trim().length < MIN_NOTE}
                    onClick={() => run(() => api.fraudAct(a.id, "close", note))}>Close: not suspicious</button>
            {a.status === "open" && <button className="ghost" disabled={busy || note.trim().length < 10}
                    onClick={() => run(() => api.fraudAct(a.id, "escalate", note))}>Escalate</button>}
            <button className="btn" disabled={busy} onClick={() => run(() => api.fraudAct(a.id, "draft_str", note))}>
              Draft a report</button>
          </div>
        </>))}
      {err && <p className="err" role="alert">{err}</p>}

      {a.actions.length > 0 && (
        <>
          <h3>History</h3>
          <ul className="plain">{a.actions.map((x, i) => (
            <li key={i}>{when(x.at)}: {x.who} — {x.action.replaceAll("_", " ")}{x.note && <span className="fine"> “{x.note}”</span>}</li>))}
          </ul>
        </>)}
    </section>
  );
}

export default function Fraud() {
  const { user } = useAuth();
  const [stats, setStats] = useState(null);
  const [rows, setRows] = useState([]);
  const [filter, setFilter] = useState("active");
  const [open, setOpen] = useState(null);
  const [msg, setMsg] = useState("");
  const load = () => { api.fraudStats().then(setStats); api.fraudAlerts(filter).then(setRows); };
  useEffect(load, [filter]);
  const scan = async () => {
    const r = await api.fraudScan();
    setMsg(`Scanned ${r.customers} customers: ${r.new_alerts} new alert${r.new_alerts === 1 ? "" : "s"}.`);
    load();
  };
  return (
    <>
      <h1>Fraud and AML alerts</h1>
      {stats && (
        <div className="grid3">
          <div className="card"><h2>Active</h2><div className="big">{stats.active}</div>
            <p className="fine">{stats.by_severity.high} high, {stats.by_severity.medium} medium, {stats.by_severity.low} low.
              {stats.memo_warnings > 0 && <> {stats.memo_warnings} with a memo warning.</>}</p></div>
          <div className="card"><h2>Reports</h2><div className="big">{stats.str_drafted + stats.str_approved}</div>
            <p className="fine">{stats.str_drafted} awaiting approval, {stats.str_approved} approved. {stats.closed} alerts closed.</p></div>
          <div className="card"><h2>Monitored</h2><div className="big">{stats.transactions.toLocaleString("en-IN")}</div>
            <p className="fine">transactions, checked against five published rules.
              {user.role === "admin" && <> <button className="linky" onClick={scan}>Scan now</button></>}</p></div>
        </div>)}
      {msg && <p className="rule y" role="status">{msg}</p>}
      {stats && stats.transactions === 0 && (
        <p className="note">No transactions yet. To see this working, run <code>python -m app.fraud.simulate</code> in
          the backend folder: it creates clearly labelled demo customers with suspicious patterns planted in some of
          them.</p>)}
      <div className="chips">{FILTERS.map(([k, l]) => (
        <button key={k} className="chip" aria-pressed={filter === k} onClick={() => { setFilter(k); setOpen(null); }}>{l}</button>))}
      </div>
      <div className="grid2 desk">
        <section className="card">
          <h2>Queue</h2>
          {rows.length === 0 ? <p className="fine">Nothing here.</p> : (
            <ul className="list queue">{rows.map((r) => (
              <li key={r.id}>
                <span><button className="linky" onClick={() => setOpen(r.id)}>#{r.id} {r.title}</button><br />
                  <span className="fine">{r.customer}{r.assigned_to ? `, with ${r.assigned_to}` : ""}
                    {r.memo_warning ? ", memo warning" : ""}</span></span>
                <span><span className={`pill ${SEV[r.severity]}`}>{r.severity}</span></span>
              </li>))}
            </ul>)}
        </section>
        {open ? <Alert id={open} onChange={load} /> :
          <section className="card"><p className="fine">Choose an alert. You’ll see the rule that fired, the exact
            transactions behind it, and a drafted summary written only from those facts.</p></section>}
      </div>
    </>
  );
}
