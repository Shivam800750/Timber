import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, inr } from "../api.js";
import { DocumentCard, DocumentUpload } from "../components/Docs.jsx";

const STEPS = [
  { title: "The loan", fields: [["loan_amount", "Loan amount (₹)", 10000, 5000000], ["tenure_months", "Tenure (months, 12 to 60)", 12, 60]] },
  { title: "Income and debts", fields: [["monthly_income", "Monthly income (₹)", 1, 10000000], ["existing_emi", "Total of your other monthly EMIs (₹)", 0, 10000000]] },
  { title: "Credit", fields: [["card_limit", "Total credit card limit (₹)", 0, 10000000], ["card_balance", "Card balance you owe now (₹)", 0, 10000000], ["credit_history_months", "How long you’ve had credit (months)", 0, 600]] },
  { title: "Repayment record", fields: [["num_late_payments_24m", "Late payments in the last 24 months", 0, 48], ["num_enquiries_6m", "Credit applications in the last 6 months", 0, 30]] },
];
const EMPTY = { loan_amount: "", tenure_months: "", monthly_income: "", existing_emi: "", card_limit: "", card_balance: "", credit_history_months: "", num_late_payments_24m: "", num_enquiries_6m: "" };

export default function Apply() {
  const go = useNavigate();
  const [step, setStep] = useState(0);
  const [v, setV] = useState(EMPTY);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [docs, setDocs] = useState([]);
  const docStep = step === STEPS.length;
  const review = step === STEPS.length + 1;
  const total = STEPS.length + 2;
  const labels = Object.fromEntries(STEPS.flatMap((s) => s.fields.map((f) => [f[0], f[1]])));
  const next = (e) => { e.preventDefault(); setErr(""); setStep(step + 1); };
  const submit = async () => {
    setErr(""); setBusy(true);
    try {
      const body = { ...Object.fromEntries(Object.entries(v).map(([k, x]) => [k, Number(x)])),
                     document_ids: docs.filter((d) => d.status !== "unreadable").map((d) => d.id) };
      const a = await api.apply(body);
      go(`/applications/${a.id}`);
    } catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
  return (
    <section className="card narrow">
      <h1>Apply for a personal loan</h1>
      <div className="steps" role="progressbar" aria-valuenow={step + 1} aria-valuemin={1} aria-valuemax={total}
           aria-label={`Step ${step + 1} of ${total}`}>
        {Array.from({ length: total }, (_, i) => <span key={i} className={i <= step ? "on" : ""} />)}
      </div>
      <p className="fine" style={{ marginTop: 0 }}>We never ask for religion, gender, caste, marital status or PIN code, and they are never used.</p>
      {docStep ? (
        <>
          <h2>Proof of income</h2>
          <p>Upload a recent payslip or bank statement as a PDF, if you have one. We read the figures and compare them
            with what you told us. This step is optional.</p>
          <p className="fine">If the document and your answers don’t match, a person checks the application before
            it’s final. Nothing is changed automatically.</p>
          <DocumentUpload docs={docs} setDocs={setDocs} />
          <div className="row">
            <button type="button" className="ghost" onClick={() => setStep(step - 1)}>Back</button>
            <button className="btn" onClick={() => setStep(step + 1)}>{docs.length ? "Next" : "Skip"}</button>
          </div>
        </>
      ) : !review ? (
        <form onSubmit={next}>
          <h2>{STEPS[step].title}</h2>
          {STEPS[step].fields.map(([k, label, min, max]) => (
            <div key={k}>
              <label htmlFor={k}>{label}</label>
              <input id={k} type="number" inputMode="numeric" required min={min} max={max} value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} />
            </div>
          ))}
          <div className="row">
            {step > 0 && <button type="button" className="ghost" onClick={() => setStep(step - 1)}>Back</button>}
            <button className="btn">Next</button>
          </div>
        </form>
      ) : (
        <>
          <h2>Check your details</h2>
          <dl className="dl">
            {Object.keys(labels).map((k) => (<div key={k}><dt>{labels[k]}</dt><dd>{k.includes("months") || k.startsWith("num_") ? v[k] : inr(v[k])}</dd></div>))}
          </dl>
          {docs.length > 0 && <><h3>Documents</h3>{docs.map((d) => <DocumentCard key={d.id} doc={d} />)}</>}
          {err && <p className="err" role="alert">{err}</p>}
          <div className="row">
            <button className="ghost" onClick={() => setStep(step - 1)}>Back</button>
            <button className="btn" onClick={submit} disabled={busy}>{busy ? "Checking…" : "Submit application"}</button>
          </div>
        </>
      )}
    </section>
  );
}
