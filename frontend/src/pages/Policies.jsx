import { useEffect, useState } from "react";
import { api } from "../api.js";

const STATUS = { draft: ["", "Draft"], live: ["approved", "Live"], quarantined: ["declined", "Quarantined"],
                 superseded: ["", "Superseded"], retired: ["", "Retired"] };
const BLANK = { code: "", title: "", version: "", effective: "", category: "circular", supersedes: "" };

function Pill({ status }) {
  const [cls, label] = STATUS[status] || ["", status];
  return <span className={`pill ${cls}`}>{label}</span>;
}

function Preview({ doc, onChange }) {
  const [err, setErr] = useState("");
  const act = async (fn) => { setErr(""); try { await fn(); onChange(); } catch (e) { setErr(e.message); } };
  return (
    <div className="doc">
      <div className="row between" style={{ margin: 0 }}>
        <b>{doc.code} v{doc.version}: {doc.title}</b><Pill status={doc.status} />
      </div>
      <p className="fine" style={{ marginTop: ".3rem" }}>{doc.pages} pages, {doc.passages} passages, effective {doc.effective}
        {doc.supersedes && <>, replaces {doc.supersedes}</>}.</p>
      {doc.findings?.length > 0 && (
        <div className="finding" role="alert">
          <b>{doc.status === "quarantined" ? "Can’t be published. Hidden text found:" : "Check these lines before publishing:"}</b>
          <ul className="plain">{doc.findings.slice(0, 5).map((f, i) => <li key={i}>“{f.excerpt}”</li>)}</ul>
        </div>)}
      {doc.chunks && (
        <details className="why">
          <summary>What the assistant will read ({doc.passages} passages)</summary>
          {doc.chunks.slice(0, 12).map((c) => (
            <p key={`${c.page}.${c.seq}`}><b>p{c.page}.{c.seq}</b> {c.text}</p>))}
          {doc.passages > 12 && <p className="fine">…and {doc.passages - 12} more.</p>}
        </details>)}
      {err && <p className="err" role="alert">{err}</p>}
      <div className="row">
        {doc.status === "draft" && <button className="btn" onClick={() => act(() => api.publishPolicy(doc.id))}>Publish</button>}
        {doc.status === "live" && <button className="ghost" onClick={() => act(() => api.retirePolicy(doc.id))}>Retire</button>}
        {["draft", "quarantined"].includes(doc.status) &&
          <button className="ghost" onClick={() => act(() => api.deletePolicy(doc.id))}>Delete</button>}
        <a className="ghost" href={`/api/policies/${doc.id}/file`} target="_blank" rel="noreferrer">Open the PDF</a>
      </div>
    </div>
  );
}

export default function Policies() {
  const [lib, setLib] = useState(null);
  const [f, setF] = useState(BLANK);
  const [file, setFile] = useState(null);
  const [fresh, setFresh] = useState(null);
  const [open, setOpen] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => api.policies().then(setLib).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const submit = async (e) => {
    e.preventDefault(); setErr(""); setBusy(true);
    try { setFresh(await api.uploadPolicy(f, file)); setF(BLANK); setFile(null); e.target.reset(); load(); }
    catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
  const view = async (id) => setOpen(open?.id === id ? null : await api.policy(id));
  const changed = async () => { load(); if (fresh) setFresh(await api.policy(fresh.id)); if (open) setOpen(await api.policy(open.id)); };

  return (
    <>
      <section className="card">
        <h2>Add a policy or circular</h2>
        <p className="fine" style={{ marginTop: 0 }}>Upload the PDF as published, for example an RBI circular downloaded from rbi.org.in.
          It’s checked and split into passages, and stays a draft until you publish it. Use the same code for a new
          version and the old one is replaced when the new one goes live. To replace a built-in sample, use its code
          (P1 to P9).</p>
        <form onSubmit={submit}>
          <div className="grid2">
            <div><label htmlFor="pc">Code</label><input id="pc" value={f.code} onChange={set("code")} required placeholder="RBI/2025-26/45" /></div>
            <div><label htmlFor="pv">Version</label><input id="pv" value={f.version} onChange={set("version")} required placeholder="1.0" /></div>
          </div>
          <label htmlFor="pt">Title</label><input id="pt" value={f.title} onChange={set("title")} required minLength={3} />
          <div className="grid2">
            <div><label htmlFor="pe">Effective from</label><input id="pe" type="date" value={f.effective} onChange={set("effective")} required /></div>
            <div><label htmlFor="pk">Type</label>
              <select id="pk" value={f.category} onChange={set("category")} style={{ width: "100%" }}>
                <option value="circular">Regulator circular</option><option value="policy">Bank policy</option></select></div>
          </div>
          <label htmlFor="ps">Replaces (optional code)</label><input id="ps" value={f.supersedes} onChange={set("supersedes")} placeholder="P2" />
          <label htmlFor="pf">PDF</label><input id="pf" type="file" accept="application/pdf" required onChange={(e) => setFile(e.target.files?.[0])} />
          {err && <p className="err" role="alert">{err}</p>}
          <button className="btn" disabled={busy}>{busy ? "Reading…" : "Upload as draft"}</button>
        </form>
        {fresh && <Preview doc={fresh} onChange={changed} />}
      </section>

      {lib && (
        <section className="card">
          <h2>Library</h2>
          <div className="scroll"><table>
            <thead><tr><th>Code</th><th>Title</th><th>Version</th><th>Effective</th><th>Passages</th><th>Status</th><th></th></tr></thead>
            <tbody>
              {lib.uploaded.map((d) => (
                <tr key={d.id}><td>{d.code}</td><td>{d.title}</td><td>{d.version}</td><td>{d.effective}</td><td>{d.passages}</td>
                  <td><Pill status={d.status} /></td>
                  <td><button className="linky" onClick={() => view(d.id)}>{open?.id === d.id ? "Hide" : "View"}</button></td></tr>))}
              {lib.builtin.map((b) => (
                <tr key={b.code}><td>{b.code}</td><td>{b.title} <span className="fine">(built-in sample)</span></td><td>{b.version}</td>
                  <td>{b.effective}</td><td>1</td>
                  <td><Pill status={b.status} />{b.replaced_by && <span className="fine"> by {b.replaced_by}</span>}</td><td></td></tr>))}
            </tbody></table></div>
          {open && <Preview doc={open} onChange={changed} />}
          <p className="fine">Published documents are never edited or deleted, only superseded or retired, so any past
            answer can be traced to exactly what the assistant was reading at the time. Each answer records the corpus
            version it came from. After replacing a policy, re-label the evaluation questions that pointed at it.</p>
        </section>)}
    </>
  );
}
