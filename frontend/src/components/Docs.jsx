import { useState } from "react";
import { api, inr } from "../api.js";

const FIELD = {
  net_monthly_income: "Net pay", gross_monthly_income: "Gross pay", employer: "Employer", pay_period: "Pay period",
  salary_credits: "Salary credited", emi_debits: "Loan repayments",
};
const STATUS = {
  verified: ["approved", "Read and checked"], incomplete: ["", "Main figure not found"],
  flagged: ["declined", "Needs a person to check"], unreadable: ["declined", "Couldn’t be read"],
};
const KIND = { payslip: "Payslip", bank_statement: "Bank statement" };

/** What was read from one document, with the line each figure came from. */
export function DocumentCard({ doc, onRemove, showFile = false }) {
  const [cls, label] = STATUS[doc.status] || ["", doc.status];
  return (
    <div className="doc">
      <div className="row between" style={{ margin: 0 }}>
        <b>{KIND[doc.kind]}: {doc.filename}</b>
        <span className={`pill ${cls}`}>{label}</span>
      </div>
      {doc.message && <p className="fine" style={{ marginTop: ".3rem" }}>{doc.message}</p>}
      {Object.keys(doc.extracted || {}).length > 0 && (
        <dl className="dl">{Object.entries(doc.extracted).map(([k, f]) => (
          <div key={k}><dt>{FIELD[k] || k}<span className="evidence">“{f.evidence}”</span></dt>
            <dd>{typeof f.value === "number" ? inr(f.value) : f.value}</dd></div>))}
        </dl>)}
      {doc.findings?.length > 0 && (
        <div className="finding" role="alert">
          <b>Found in this file:</b>
          <ul className="plain">{doc.findings.slice(0, 4).map((f, i) => (
            <li key={i}>{{ hidden_instruction: "Hidden instruction to the system", hidden_text: "Hidden text",
                           instruction: "Instruction aimed at the system" }[f.kind] || f.kind}: “{f.excerpt}”</li>))}
          </ul>
        </div>)}
      {doc.notes?.map((n) => <p key={n} className="fine">{n}</p>)}
      <div className="row" style={{ marginTop: ".5rem" }}>
        {showFile && <a className="ghost" href={`/api/documents/${doc.id}/file`} target="_blank" rel="noreferrer">Open the PDF</a>}
        {onRemove && <button className="ghost" onClick={() => onRemove(doc.id)}>Remove</button>}
      </div>
    </div>
  );
}

/** Upload one or more documents; reports back the ids to attach to the application. */
export function DocumentUpload({ docs, setDocs }) {
  const [kind, setKind] = useState("payslip");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const pick = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setErr(""); setBusy(true);
    try { setDocs([...docs, await api.uploadDocument(kind, file)]); }
    catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
  const remove = async (id) => {
    try { await api.deleteDocument(id); setDocs(docs.filter((d) => d.id !== id)); } catch (x) { setErr(x.message); }
  };
  return (
    <>
      {docs.map((d) => <DocumentCard key={d.id} doc={d} onRemove={remove} />)}
      {docs.length < 3 && (
        <div className="row">
          <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Type of document">
            <option value="payslip">Payslip</option><option value="bank_statement">Bank statement</option>
          </select>
          <label className="btn upload" style={{ margin: 0 }}>
            {busy ? "Reading…" : "Choose a PDF"}
            <input type="file" accept="application/pdf" onChange={pick} disabled={busy} hidden />
          </label>
        </div>)}
      {err && <p className="err" role="alert">{err}</p>}
    </>
  );
}

/** What the documents showed, set against what the applicant declared. */
export function Evidence({ ev, staff = false }) {
  if (!ev) return null;
  const said = staff ? "Declared" : "You told us";
  return (
    <>
      {ev.income && (
        <div className={`rule ${ev.income.difference_pct > 10 ? "n" : "y"}`}>
          Monthly income: {said} {inr(ev.income.declared)}; {staff ? "the" : "your"} document shows {inr(ev.income.documented)}.
        </div>)}
      {ev.emi && (
        <div className={`rule ${ev.emi.documented > ev.emi.declared * 1.1 + 500 ? "n" : "y"}`}>
          Other EMIs: {said} {inr(ev.emi.declared)}; {staff ? "the" : "your"} statement shows {inr(ev.emi.documented)}.
        </div>)}
      {ev.flagged && <div className="rule n">A document contains hidden text or instructions aimed at the system.</div>}
    </>
  );
}
