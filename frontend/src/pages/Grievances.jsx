import { useEffect, useState } from "react";
import { api } from "../api.js";

export default function Grievances() {
  const [list, setList] = useState(null);
  const [f, setF] = useState({ subject: "", description: "" });
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const load = () => api.grievances().then(setList).catch(() => setList([]));
  useEffect(() => { load(); }, []);
  const submit = async (e) => {
    e.preventDefault(); setErr(""); setMsg("");
    try {
      const g = await api.grievance({ kind: "complaint", ...f });
      setMsg(`Thank you. Your reference is ${g.ref}. We acknowledge within 2 working days and aim to resolve within 30 days.`);
      setF({ subject: "", description: "" }); load();
    } catch (x) { setErr(x.message); }
  };
  const label = { complaint: "Complaint", wrong_answer: "Wrong answer flagged", callback: "Call back" };
  return (
    <div className="grid2">
      <form className="card" onSubmit={submit}>
        <h1>Raise a complaint</h1>
        <label htmlFor="s">What is it about?</label>
        <input id="s" value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })} required minLength={3} maxLength={150} />
        <label htmlFor="d">Tell us more</label>
        <textarea id="d" rows={5} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} maxLength={2000} />
        {msg && <p className="rule y" role="status">{msg}</p>}
        {err && <p className="err" role="alert">{err}</p>}
        <button className="btn">Send</button>
        <p className="fine">If you aren’t satisfied with our reply, you can escalate to the RBI Integrated Ombudsman.</p>
      </form>
      <section className="card">
        <h2>Your requests</h2>
        {list === null ? <p>Loading…</p> : list.length === 0 ? <p className="fine">Nothing yet.</p> : (
          <ul className="list">{list.map((g) => <li key={g.id}><span><b>{g.ref}</b> {label[g.kind]}: {g.subject}</span><span className="pill">{g.status}</span></li>)}</ul>
        )}
      </section>
    </div>
  );
}
