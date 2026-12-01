import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../App.jsx";

const day = (t) => t ? new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
const KEEP = (years) => ({
  now: "Erased straight away", closure: `Kept ${years} years after you close the account, then erased`,
  transaction: `Each kept ${years} years from its own date`, log: "Kept 1 year",
});
const STATUS = { received: ["", "In progress"], completed: ["approved", "Done"], declined: ["declined", "Declined"] };

function Choice({ k, c, onChange, aiAvailable }) {
  return (
    <div className="choice">
      <label className="switch">
        <input type="checkbox" checked={c.granted} onChange={(e) => onChange(k, e.target.checked)} />
        <span><b>{c.title}</b></span>
      </label>
      <p className="fine">{c.detail}</p>
      <p className="fine">
        {c.basis === "consent" ? "Off unless you say yes." : "On unless you say no."}
        {c.history.length > 0 && <> Last changed {day(c.history[c.history.length - 1].at)}.</>}
        {k === "ai_wording" && !aiAvailable && <> AI rewording isn’t switched on for this bank right now, but your choice is kept.</>}
      </p>
    </div>
  );
}

function Erase({ open, onDone }) {
  const [plan, setPlan] = useState(null);
  const [typed, setTyped] = useState("");
  const [err, setErr] = useState("");
  if (open) return <p className="note">Your request to close the account is with us. You’ll get an email when it’s done.</p>;
  const send = async () => {
    setErr("");
    try { await api.dataRequest("erasure", "", typed); setPlan(null); setTyped(""); onDone(); } catch (e) { setErr(e.message); }
  };
  return (
    <>
      {!plan ? <button className="ghost" onClick={() => api.erasurePreview().then(setPlan)}>See what would be erased</button> : (
        <>
          <div className="scroll"><table>
            <thead><tr><th>What</th><th>What happens</th></tr></thead>
            <tbody>{plan.rows.filter((r) => r.action !== "nothing held").map((r) => (
              <tr key={r.key}><td>{r.what}</td>
                <td>{r.action === "erase now" ? <b>Erased straight away</b> : <>Kept until {day(r.until)}<br />
                  <span className="fine">{r.basis}{r.note && `. ${r.note}`}</span></>}</td></tr>))}
            </tbody></table></div>
          <p className="fine">Anything kept is locked away: you won’t be able to sign in, and staff can’t browse it. We
            erase each item on its date. Banks have to keep some records by law, and only for as long as the law says.</p>
          <label htmlFor="er">Type ERASE to confirm</label>
          <div className="row" style={{ marginTop: ".3rem" }}>
            <input id="er" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" style={{ maxWidth: "10rem" }} />
            <button className="btn danger" disabled={typed !== "ERASE"} onClick={send}>Close my account</button>
          </div>
        </>)}
      {err && <p className="err" role="alert">{err}</p>}
    </>
  );
}

export default function Privacy() {
  const { user, setUser } = useAuth();
  const [d, setD] = useState(null);
  const [name, setName] = useState("");
  const [nom, setNom] = useState({ name: "", relationship: "", email: "" });
  const [fix, setFix] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const load = () => api.privacy().then((x) => {
    setD(x); setName(x.profile.full_name); setNom(x.nominee || { name: "", relationship: "", email: "" });
  });
  useEffect(() => { load(); }, []);
  if (!d) return <p>Loading…</p>;

  const run = async (fn, ok) => {
    setErr(""); setMsg("");
    try { await fn(); setMsg(ok); await load(); } catch (e) { setErr(e.message); }
  };
  const keep = KEEP(d.keep_years);

  return (
    <>
      <h1>My data</h1>
      <p className="fine" style={{ marginTop: 0 }}>What we hold about you, what we do with it, and your rights under
        India’s Digital Personal Data Protection Act. We reply to every request within {d.response_days} days at most.</p>
      {msg && <p className="rule y" role="status">{msg}</p>}
      {err && <p className="err" role="alert">{err}</p>}
      <div className="grid2">
        <div>
          <section className="card">
            <div className="row between" style={{ marginTop: 0 }}><h2>What we hold</h2>
              <a className="btn" href="/api/privacy/export" download>Download a copy</a></div>
            <div className="scroll"><table>
              <thead><tr><th>What</th><th>Why</th><th>If you close your account</th></tr></thead>
              <tbody>{d.categories.map((c) => (
                <tr key={c.key}><td>{c.what}</td><td className="fine">{c.why}</td>
                  <td>{keep[c.keep]}<br /><span className="fine">{c.basis}</span></td></tr>))}
              </tbody></table></div>
            <p className="fine">The download is a JSON file any program can open. {d.excluded}</p>
          </section>
          <section className="card">
            <h2>Who else sees it</h2>
            <ul className="plain">{d.shared_with.map((s) => (
              <li key={s.who}><b>{s.who}</b>: {s.what}. <span className="fine">{s.when}.</span></li>))}</ul>
            <h2>Your rights</h2>
            <ul>{d.rights.map((r) => <li key={r}>{r}</li>)}</ul>
            <p className="fine">Not happy with how we handled a request? Raise it under Help. If we don’t put it right,
              you can complain to the Data Protection Board of India.</p>
          </section>
        </div>
        <div>
          <section className="card">
            <h2>Your choices</h2>
            {Object.entries(d.choices).map(([k, c]) => (
              <Choice key={k} k={k} c={c} aiAvailable={d.ai_available}
                      onChange={(p, g) => {
                        setD({ ...d, choices: { ...d.choices, [p]: { ...d.choices[p], granted: g } } });  // show it at once
                        run(() => api.setConsent(p, g), g ? "Saved: switched on." : "Saved: switched off.");
                      }} />))}
          </section>
          <section className="card">
            <h2>Your details</h2>
            <label htmlFor="nm">Name</label>
            <div className="row" style={{ marginTop: ".3rem" }}>
              <input id="nm" value={name} onChange={(e) => setName(e.target.value)} maxLength={100} />
              <button className="ghost" disabled={name.trim() === d.profile.full_name || name.trim().length < 2}
                      onClick={() => run(async () => { const r = await api.correctName(name); setUser({ ...user, full_name: r.full_name }); }, "Your name is corrected.")}>
                Save</button>
            </div>
            <p className="fine">Email: {d.profile.email}. To correct anything else, including figures on an
              application, ask below.</p>
            <label htmlFor="fx">Ask us to correct something</label>
            <textarea id="fx" rows={2} value={fix} onChange={(e) => setFix(e.target.value)} maxLength={2000}
                      placeholder="What’s wrong, and what it should say" />
            <div className="row"><button className="ghost" disabled={fix.trim().length < 10}
              onClick={() => run(async () => { await api.dataRequest("correction", fix); setFix(""); }, "Sent. We’ll email you when it’s done.")}>
              Send</button></div>
          </section>
          <section className="card">
            <h2>Your nominee</h2>
            <p className="fine" style={{ marginTop: 0 }}>Someone who can use these rights for you if you die or can’t
              act yourself.</p>
            <div className="grid3 tight">
              <div><label htmlFor="n1">Name</label><input id="n1" value={nom.name} onChange={(e) => setNom({ ...nom, name: e.target.value })} /></div>
              <div><label htmlFor="n2">Relationship</label><input id="n2" value={nom.relationship} onChange={(e) => setNom({ ...nom, relationship: e.target.value })} /></div>
              <div><label htmlFor="n3">Email</label><input id="n3" type="email" value={nom.email} onChange={(e) => setNom({ ...nom, email: e.target.value })} /></div>
            </div>
            <div className="row">
              <button className="ghost" onClick={() => run(() => api.setNominee(nom), "Your nominee is saved.")}>Save</button>
              {d.nominee && <button className="ghost" onClick={() => run(() => api.clearNominee(), "Your nominee is removed.")}>Remove</button>}
            </div>
          </section>
          {user.role === "customer" && (
            <section className="card">
              <h2>Close your account and erase your data</h2>
              <Erase open={d.erasure_open} onDone={() => { setMsg("Request sent. We’ll email you when it’s done."); load(); }} />
            </section>)}
          {d.requests.length > 0 && (
            <section className="card">
              <h2>Your requests</h2>
              <ul className="list">{d.requests.map((r) => (
                <li key={r.id}>
                  <span><b>{r.ref}</b> {r.kind === "erasure" ? "Close account" : "Correction"}<br />
                    <span className="fine">Sent {day(r.created_at)}{r.status === "received" ? `, reply by ${day(r.due_at)}` : `, answered ${day(r.completed_at)}`}</span>
                    {r.resolution && <><br /><span className="fine">“{r.resolution}”</span></>}</span>
                  <span><span className={`pill ${STATUS[r.status][0]}`}>{STATUS[r.status][1]}</span></span>
                </li>))}</ul>
            </section>)}
        </div>
      </div>
    </>
  );
}
