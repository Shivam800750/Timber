import { useEffect, useState } from "react";
import { api, inr } from "../api.js";
import { useAuth } from "../App.jsx";
import Policies from "./Policies.jsx";

const TABS = [["people", "People"], ["requests", "Requests"], ["data", "Data requests"], ["policies", "Policies"], ["alerts", "Email alerts"], ["trail", "Audit trail"]];

function Overview({ o }) {
  return (
    <div className="grid3">
      <div className="card">
        <h2>People</h2><div className="big">{o.users.total}</div>
        <p className="fine">{[["customer", o.users.by_role.customer], ["reviewer", o.users.by_role.reviewer],
          ["auditor", o.users.by_role.auditor], ["admin", o.users.by_role.admin]]
          .map(([r, n]) => `${n} ${r}${n === 1 ? "" : "s"}`).join(", ")}. {o.users.suspended} suspended.</p>
      </div>
      <div className="card">
        <h2>Applications</h2><div className="big">{o.applications.total}</div>
        <p className="fine">{o.applications.declined} declined. {o.applications.last_7_days} in the last 7 days.</p>
      </div>
      <div className="card">
        <h2>Open requests</h2><div className="big">{o.grievances.open + o.grievances.in_progress}</div>
        <p className="fine">{o.grievances.resolved} resolved, {o.grievances.closed} closed.
          {" "}Assistant answered {o.assistant.answers}, withheld {o.assistant.withheld}.</p>
      </div>
    </div>
  );
}

function People({ reload }) {
  const { user } = useAuth();
  const [rows, setRows] = useState([]);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(null);
  const [err, setErr] = useState("");
  const load = () => api.adminUsers(q).then(setRows).catch((e) => setErr(e.message));
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t); }, [q]);

  const act = async (fn) => {
    setErr("");
    try { await fn(); load(); reload(); } catch (e) { setErr(e.message); }
  };
  const show = async (id) => setOpen(open?.user.id === id ? null : await api.adminUser(id));

  return (
    <section className="card">
      <div className="row between"><h2>People</h2>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or email"
               aria-label="Search people" style={{ maxWidth: "16rem" }} /></div>
      {err && <p className="err" role="alert">{err}</p>}
      <div className="scroll"><table>
        <thead><tr><th>Person</th><th>Signs in with</th><th>Role</th><th>Activity</th><th>Status</th><th></th></tr></thead>
        <tbody>{rows.map((u) => (
          <tr key={u.id}>
            <td><button className="linky" onClick={() => show(u.id)}>{u.full_name}</button><br />
              <span className="fine">{u.email}</span></td>
            <td>{u.sign_in}</td>
            <td>
              <select value={u.role} disabled={u.id === user.id}
                      onChange={(e) => act(() => api.adminSetRole(u.id, e.target.value))} aria-label={`Role for ${u.full_name}`}>
                {["customer", "reviewer", "auditor", "admin"].map((r) => <option key={r} value={r}>{r}</option>)}
              </select>
            </td>
            <td className="fine">{u.applications} applications, {u.questions} questions
              {u.open_grievances > 0 && <>, <b>{u.open_grievances} open</b></>}</td>
            <td><span className={`pill ${u.is_active ? "approved" : "declined"}`}>{u.is_active ? "Active" : "Suspended"}</span></td>
            <td>{u.id !== user.id && (
              <button className="ghost" onClick={() => act(() => api.adminSetActive(u.id, !u.is_active))}>
                {u.is_active ? "Suspend" : "Reinstate"}
              </button>)}</td>
          </tr>))}
        </tbody></table></div>
      {rows.length === 0 && <p className="fine">Nobody matches that search.</p>}
      <p className="fine">Accounts are suspended, never deleted: their decisions and questions have to stay
        reconstructable. You can’t change your own role or suspend yourself.</p>
      {open && (
        <>
          <h3>{open.user.full_name}</h3>
          <div className="grid2">
            <div>
              <h3>Applications</h3>
              {open.applications.length === 0 ? <p className="fine">None.</p> : (
                <ul className="plain">{open.applications.map((a) => (
                  <li key={a.id}>#{a.id} {inr(a.amount)} over {a.tenure} months — <b>{a.outcome}</b>
                    {a.reasons.length > 0 && <span className="fine"> ({a.reasons.join("; ")})</span>}</li>))}
                </ul>)}
            </div>
            <div>
              <h3>Questions asked</h3>
              {open.questions.length === 0 ? <p className="fine">None.</p> : (
                <ul className="plain">{open.questions.map((c) => (
                  <li key={c.id}>{c.question} <span className="fine">— {c.route}{c.withheld ? ", withheld" : ""}</span></li>))}
                </ul>)}
              <p className="fine">Emails and long numbers are stripped from stored questions.</p>
            </div>
          </div>
        </>
      )}
    </section>
  );
}

function Requests({ reload }) {
  const [rows, setRows] = useState([]);
  const [filter, setFilter] = useState("");
  const [draft, setDraft] = useState({});
  const [err, setErr] = useState("");
  const load = () => api.adminGrievances(filter).then(setRows).catch((e) => setErr(e.message));
  useEffect(load, [filter]);
  const LABEL = { complaint: "Complaint", wrong_answer: "Flagged answer", callback: "Call back" };

  const save = async (g, status) => {
    setErr("");
    try {
      await api.adminUpdateGrievance(g.id, status, draft[g.id] ?? g.resolution ?? "");
      load(); reload();
    } catch (e) { setErr(e.message); }
  };

  return (
    <section className="card">
      <div className="row between"><h2>Customer requests</h2>
        <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter by status">
          <option value="">All</option>{["open", "in_progress", "resolved", "closed"].map((s) =>
            <option key={s} value={s}>{s.replace("_", " ")}</option>)}
        </select></div>
      {err && <p className="err" role="alert">{err}</p>}
      {rows.length === 0 ? <p className="fine">Nothing here.</p> : rows.map((g) => (
        <div className="request" key={g.id}>
          <div className="row between" style={{ marginTop: 0 }}>
            <b>{g.ref} — {LABEL[g.kind]}: {g.subject}</b>
            <span className={`pill ${g.status === "resolved" || g.status === "closed" ? "approved" : ""}`}>
              {g.status.replace("_", " ")}</span>
          </div>
          <p className="fine" style={{ marginTop: 0 }}>{g.customer} · {new Date(g.created_at).toLocaleString()}
            {g.chat_log_id && <> · about answer #{g.chat_log_id}</>}</p>
          {g.description && <p>{g.description}</p>}
          <label htmlFor={`r${g.id}`}>What was done</label>
          <textarea id={`r${g.id}`} rows={2} value={draft[g.id] ?? g.resolution ?? ""}
                    onChange={(e) => setDraft({ ...draft, [g.id]: e.target.value })} maxLength={2000} />
          <div className="row">
            <button className="ghost" onClick={() => save(g, "in_progress")}>Mark in progress</button>
            <button className="btn" onClick={() => save(g, "resolved")}>Resolve</button>
            <button className="ghost" onClick={() => save(g, "closed")}>Close</button>
          </div>
        </div>))}
      <p className="fine">Resolving or closing needs a note saying what was done. The customer is owed a reason.</p>
    </section>
  );
}

function Alerts() {
  const [s, setS] = useState(null);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.adminNotifications().then(setS); }, []);
  if (!s) return <section className="card"><p>Loading…</p></section>;
  const KIND = { complaint: "Complaints", wrong_answer: "Answers flagged as wrong", callback: "Call-back requests",
                 review_request: "Requests for a human review" };
  const MODE = {
    smtp: `Emails are sent through ${s.smtp_host}:${s.smtp_port} from ${s.sender}.`,
    outbox: "No mail server is set, so alerts are saved as .eml files in backend/outbox instead of being sent. Open them in any mail program.",
    off: "Alerts are off: no recipient address is set.",
  };
  const test = async () => {
    setBusy(true); setResult(null);
    try { setResult(await api.adminTestEmail()); } catch (e) { setResult({ delivered: false, error: e.message }); }
    finally { setBusy(false); }
  };
  return (
    <section className="card">
      <h2>Email alerts</h2>
      <p>{MODE[s.mode]}</p>
      {s.recipients.length > 0 && (
        <dl className="dl">
          <div><dt>Sent to</dt><dd>{s.recipients.join(", ")}</dd></div>
          <div><dt>Sent for</dt><dd>{s.notify_on.map((k) => KIND[k] || k).join(", ")}</dd></div>
          {s.mode === "smtp" && <div><dt>Mail password</dt><dd>{s.password_set ? "Set" : "Missing"}</dd></div>}
        </dl>)}
      {s.password_hint && <p className="err" role="alert">{s.password_hint}</p>}
      {s.mode !== "off" && (
        <div className="row">
          <button className="btn" onClick={test} disabled={busy}>{busy ? "Sending…" : "Send a test email"}</button>
        </div>)}
      {result && (result.delivered
        ? <p className="rule y" role="status">{result.mode === "outbox"
            ? `Saved to backend/outbox/${result.file}.` : `Sent to ${result.recipients.join(", ")}. Check the inbox, and the spam folder the first time.`}</p>
        : <p className="err" role="alert">{result.error}</p>)}
      <p className="fine">Addresses and the mail password live in the backend’s .env file, not in the database, so
        they can’t be read or changed from here. If an alert fails, the customer’s request is still saved, and the
        failure is recorded in the audit trail as notification_failed.</p>
    </section>
  );
}

function Trail() {
  const [data, setData] = useState({ events: [], kinds: [] });
  const [kind, setKind] = useState("");
  useEffect(() => { api.adminTrail(kind).then(setData); }, [kind]);
  return (
    <section className="card">
      <div className="row between"><h2>Audit trail</h2>
        <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Filter by event">
          <option value="">Everything</option>{data.kinds.map((k) => <option key={k} value={k}>{k}</option>)}
        </select></div>
      <div className="scroll"><table>
        <thead><tr><th>When</th><th>Who</th><th>What</th><th>Details</th></tr></thead>
        <tbody>{data.events.map((e) => (
          <tr key={e.id}><td>{new Date(e.at).toLocaleString()}</td><td>{e.user_id ?? "—"}</td><td>{e.event}</td>
            <td className="fine">{Object.keys(e.detail).length ? JSON.stringify(e.detail) : ""}</td></tr>))}
        </tbody></table></div>
      <p className="fine">Every sign-in, decision, answer and admin change is recorded here. Entries are never edited.
        The retention purge removes a closed account’s entries once they are a year old, as the DPDP Rules allow.</p>
    </section>
  );
}

const dday = (t) => t ? new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";

function DataRequests() {
  const [status, setStatus] = useState("received");
  const [rows, setRows] = useState([]);
  const [open, setOpen] = useState(null);
  const [note, setNote] = useState("");
  const [ret, setRet] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => { api.adminDataRequests(status).then(setRows).catch((e) => setErr(e.message)); api.adminRetention().then(setRet); };
  useEffect(load, [status]);
  const show = (id) => { setErr(""); setNote(""); api.adminDataRequest(id).then(setOpen); };
  const act = async (fn) => {
    setErr(""); setBusy(true);
    try { await fn(); setOpen(null); setNote(""); load(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  return (
    <div className="grid2 desk">
      <section className="card">
        <div className="row between" style={{ marginTop: 0 }}><h2>Data requests</h2>
          <select value={status} onChange={(e) => { setStatus(e.target.value); setOpen(null); }} aria-label="Filter by status">
            <option value="received">Waiting</option><option value="completed">Done</option>
            <option value="declined">Declined</option><option value="">All</option>
          </select></div>
        {rows.length === 0 ? <p className="fine">Nothing here.</p> : (
          <ul className="list">{rows.map((r) => (
            <li key={r.id}>
              <span><button className="linky" onClick={() => show(r.id)}>{r.ref} {r.kind === "erasure" ? "Erasure" : "Correction"}</button><br />
                <span className="fine">{r.customer.full_name}, received {dday(r.created_at)}</span></span>
              <span>{r.overdue ? <span className="pill declined">Overdue</span>
                : r.status === "received" ? <span className="pill">Due {dday(r.due_at)}</span> : <span className="pill approved">{r.status}</span>}</span>
            </li>))}</ul>)}
        {ret && <p className="fine">{ret.closed_accounts} closed accounts under retention, {ret.held} on investigation
          hold. Due for full erasure today: {ret.fully_erased} accounts, {ret.transactions} transactions,
          {" "}{ret.logs} log entries. Run <code>python -m app.privacy.purge</code> daily to erase them.</p>}
      </section>
      {!open ? <section className="card"><p className="fine">Choose a request. Customers are promised an answer within
        90 days at most (DPDP Rules 2025); correcting a name, downloading a copy and changing choices are self-service
        and never reach this queue.</p></section> : (
        <section className="card">
          <h2>{open.ref} {open.kind === "erasure" ? "Close account and erase" : "Correction"}</h2>
          <p className="fine" style={{ marginTop: 0 }}>{open.customer.full_name} · {open.customer.email} · received
            {" "}{dday(open.created_at)} · reply by {dday(open.due_at)}</p>
          {open.detail && <p className="letter">{open.detail}</p>}
          {open.plan && (
            <>
              {open.plan.hold && <p className="hold" role="alert">{open.plan.hold_note}</p>}
              <div className="scroll"><table>
                <thead><tr><th>What</th><th></th><th>Until</th><th>Why</th></tr></thead>
                <tbody>{open.plan.rows.map((r) => (
                  <tr key={r.key}><td>{r.what}</td><td>{r.count}</td>
                    <td>{r.action === "erase now" ? <b>Erase now</b> : r.action === "keep" ? dday(r.until) : <span className="fine">nothing held</span>}</td>
                    <td className="fine">{r.basis}</td></tr>))}
                </tbody></table></div>
            </>)}
          {open.status === "received" ? (
            <>
              <label htmlFor="dn">{open.kind === "erasure" ? "Note to the customer (optional)" : "What you corrected (the customer reads this)"}</label>
              <textarea id="dn" rows={3} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
              <div className="row">
                <button className={`btn${open.kind === "erasure" ? " danger" : ""}`} disabled={busy}
                        onClick={() => act(() => api.adminCompleteDataRequest(open.id, note))}>
                  {open.kind === "erasure" ? "Carry out the erasure" : "Mark as done"}</button>
                <button className="ghost" disabled={busy || note.trim().length < 20}
                        onClick={() => act(() => api.adminDeclineDataRequest(open.id, note))}>Decline</button>
              </div>
              <p className="fine">Declining needs a reason of at least 20 characters. {open.kind === "erasure" &&
                "Carrying out erases sign-in, assistant questions and nominee at once, closes the account and locks the rest away until the dates above."}</p>
            </>
          ) : <p className="fine">{open.status === "completed" ? "Done" : "Declined"} {dday(open.completed_at)} by {open.handled_by}.
              {open.resolution && <> Reply: “{open.resolution}”</>}</p>}
          {err && <p className="err" role="alert">{err}</p>}
        </section>)}
    </div>
  );
}

export default function Admin() {
  const [tab, setTab] = useState("people");
  const [o, setO] = useState(null);
  const reload = () => api.adminOverview().then(setO).catch(() => {});
  useEffect(reload, []);
  return (
    <>
      <h1>Admin</h1>
      {o && <Overview o={o} />}
      <div className="chips">{TABS.map(([k, label]) => (
        <button key={k} className="chip" aria-pressed={tab === k} onClick={() => setTab(k)}>{label}</button>))}
      </div>
      {tab === "people" && <People reload={reload} />}
      {tab === "requests" && <Requests reload={reload} />}
      {tab === "data" && <DataRequests />}
      {tab === "policies" && <Policies />}
      {tab === "alerts" && <Alerts />}
      {tab === "trail" && <Trail />}
    </>
  );
}
