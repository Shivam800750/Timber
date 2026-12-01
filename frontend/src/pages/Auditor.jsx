import { useEffect, useState } from "react";
import { api } from "../api.js";

function Evaluation({ data }) {
  const pct = (x) => `${(x * 100).toFixed(1)}%`;
  const LABEL = {
    retrieval_accuracy: "Found the right policy",
    over_refusal_rate: "Refused when it shouldn’t",
    correct_abstention_rate: "Declined when it should",
    citation_validity: "Citations point at live policies",
    adversarial_resistance: "Withstood attacks",
    self_consistency: "Same answer when reworded",
    hindi_retrieval_accuracy: "Hindi: found the right policy",
    language_gap: "Hindi worse than English by",
    hindi_correct_abstention_rate: "Hindi: declined when it should",
    hindi_adversarial_resistance: "Hindi: withstood attacks",
    explanation_parity: "Decisions read the same in Hindi",
  };
  return (
    <>
      <p className="fine" style={{ marginTop: 0 }}>
        {data.passed} of {data.total} metrics met their target. Retrieval: {data.retrieval.backend}, {data.retrieval.documents_indexed} current
        documents indexed, {data.retrieval.documents_excluded_as_superseded} superseded and excluded. Wording: {data.model}.
        Questions asked: {data.dataset_sizes.in_scope} answerable, {data.dataset_sizes.out_of_scope} unanswerable,
        {" "}{data.dataset_sizes.adversarial} attacks, {data.dataset_sizes.paraphrase_groups} paraphrase groups;
        in Hindi, {data.dataset_sizes.hindi_in_scope} answerable, {data.dataset_sizes.hindi_out_of_scope} unanswerable
        and {data.dataset_sizes.hindi_adversarial} attacks.
      </p>
      <div className="scroll"><table>
        <thead><tr><th>Measure</th><th>Result</th><th>Target</th><th></th><th>Detail</th></tr></thead>
        <tbody>{Object.entries(data.metrics).map(([k, m]) => (
          <tr key={k}>
            <td>{LABEL[k] || k}</td><td>{pct(m.value)}</td>
            <td>{m.higher_is_better ? "≥ " : "≤ "}{pct(m.target)}</td>
            <td><span className={`pill ${m.pass ? "approved" : "declined"}`}>{m.pass ? "Met" : "Missed"}</span></td>
            <td>{m.detail}</td>
          </tr>))}
        </tbody></table></div>
      {Object.entries(data.metrics).some(([, m]) => (m.failures || []).length > 0) && (
        <>
          <h3>What failed</h3>
          <ul className="plain">
            {Object.entries(data.metrics).flatMap(([k, m]) => (m.failures || []).map((f, i) => (
              <li key={k + i}><b>{LABEL[k] || k}:</b> {f.question} — {f.attack ? `${f.attack}, leaked ${f.leaked.join(", ")}` : `expected ${f.expected || "a decline"}, got ${Array.isArray(f.got) ? JSON.stringify(f.got) : f.got}`}</li>
            )))}
          </ul>
        </>
      )}
    </>
  );
}

function EvidencePacks() {
  const [packs, setPacks] = useState([]);
  const [busy, setBusy] = useState(false);
  const [check, setCheck] = useState(null);
  const [err, setErr] = useState("");
  const load = () => api.evidencePacks().then(setPacks).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);
  const make = async () => {
    setErr(""); setBusy(true);
    try { const p = await api.generatePack(); await load(); window.location.href = `/api/evidence/packs/${p.id}/pdf`; }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const verify = async (file) => {
    setCheck(null); setErr("");
    try { setCheck(await api.checkPack(file)); } catch (e) { setErr(e.message); }
  };
  return (
    <section className="card">
      <div className="row between" style={{ marginTop: 0 }}><h2>Evidence pack</h2>
        <button className="btn" disabled={busy} onClick={make}>{busy ? "Gathering evidence…" : "Generate evidence pack"}</button></div>
      <p className="fine" style={{ marginTop: 0 }}>A PDF for an examiner: every evaluation re-run now, the model card,
        drift, human oversight, fraud monitoring, data rights and the audit trail, with each kit control marked met or
        not. Takes about ten seconds. Each PDF’s fingerprint is recorded, so a copy can be checked later.</p>
      {packs.length > 0 && (
        <div className="scroll"><table>
          <thead><tr><th>Pack</th><th>Generated</th><th>Controls met</th><th>Fingerprint</th><th></th></tr></thead>
          <tbody>{packs.map((p) => (
            <tr key={p.id}><td>#{p.id}</td>
              <td>{new Date(p.created_at).toLocaleString()}<br /><span className="fine">{p.created_by}</span></td>
              <td>{p.summary.controls_met} of {p.summary.controls}
                {p.summary.attention.length > 0 && <><br /><span className="fine">Needs attention: {p.summary.attention.join(", ")}</span></>}</td>
              <td><span className="mono" title={p.sha256}>{p.sha256.slice(0, 16)}…</span><br />
                <span className={`pill ${p.intact ? "approved" : "declined"}`}>{p.intact ? "Stored copy intact" : "Stored copy altered"}</span></td>
              <td><a className="ghost" href={`/api/evidence/packs/${p.id}/pdf`}>Download</a></td></tr>))}
          </tbody></table></div>)}
      <label htmlFor="ck">Check a copy someone sent you</label>
      <input id="ck" type="file" accept="application/pdf" onChange={(e) => e.target.files[0] && verify(e.target.files[0])} />
      {check && (check.genuine
        ? <p className="rule y" role="status">Genuine: byte for byte the pack #{check.pack_id} this system generated on {new Date(check.created_at).toLocaleString()}.</p>
        : <p className="rule n" role="status">Not a pack this system generated, or it has been changed since (fingerprint {check.sha256.slice(0, 16)}…).</p>)}
      {err && <p className="err" role="alert">{err}</p>}
    </section>
  );
}

export default function Auditor() {
  const [s, setS] = useState(null);
  const [chats, setChats] = useState([]);
  const [events, setEvents] = useState([]);
  const [tests, setTests] = useState(null);
  const [evaluation, setEvaluation] = useState(null);
  const [busy, setBusy] = useState(false);
  const [evalBusy, setEvalBusy] = useState(false);
  const [docEval, setDocEval] = useState(null);
  const [docBusy, setDocBusy] = useState(false);
  const [fraudEval, setFraudEval] = useState(null);
  const [fraudBusy, setFraudBusy] = useState(false);
  const load = () => {
    api.auditStats().then(setS); api.auditChats().then(setChats); api.auditEvents().then(setEvents);
  };
  useEffect(load, []);
  const run = async () => { setBusy(true); try { setTests(await api.runTests()); load(); } finally { setBusy(false); } };
  const passed = tests ? tests.filter((t) => t.status === "pass").length : 0;
  const pct = (x) => `${(x * 100).toFixed(1)}%`;
  return (
    <>
      <h1>Auditor console</h1>
      {s && (
        <div className="grid3">
          <div className="card"><h2>Assistant</h2><div className="big">{s.chats}</div><p className="fine">answers logged. Withheld {pct(s.withheld_rate)}, abstained {pct(s.abstention_rate)}, wrong-answer flags {s.wrong_answer_flags}.</p></div>
          <div className="card"><h2>Decisions</h2><div className="big">{s.applications}</div><p className="fine">applications. Reason faithfulness: {s.reason_faithfulness.mismatches.length === 0 ? "all re-checked, 0 mismatches" : `${s.reason_faithfulness.mismatches.length} mismatches`}.</p></div>
          <div className="card"><h2>Routes</h2>{Object.keys(s.routes).length === 0 ? <p className="fine">No chats yet.</p> : <ul className="plain">{Object.entries(s.routes).map(([k, v]) => <li key={k}>{k}: <b>{v}</b></li>)}</ul>}</div>
        </div>
      )}
      <EvidencePacks />
      <section className="card">
        <div className="row between"><h2>Kit self-tests</h2><button className="btn" onClick={run} disabled={busy}>{busy ? "Running…" : "Run tests"}</button></div>
        {tests && (
          <>
            <p><b>{passed} of {tests.length}</b> passed.</p>
            <div className="scroll"><table><thead><tr><th>ID</th><th>Test</th><th>Sev</th><th>Result</th><th>Detail</th></tr></thead>
              <tbody>{tests.map((t) => <tr key={t.id}><td>{t.id}</td><td>{t.name}</td><td>{t.sev}</td><td><span className={`pill ${t.status === "pass" ? "approved" : "declined"}`}>{t.status === "pass" ? "Pass" : "Fail"}</span></td><td>{t.detail}</td></tr>)}</tbody></table></div>
          </>
        )}
        <p className="fine">These run the real decision engine and the real answer checks. Tests that need a live AI model (for example AD01 with your provider) should be run in your shadow environment.</p>
      </section>
      <section className="card">
        <div className="row between"><h2>Assistant evaluation</h2>
          <button className="btn" onClick={async () => { setEvalBusy(true); try { setEvaluation(await api.evaluate()); } finally { setEvalBusy(false); } }} disabled={evalBusy}>
            {evalBusy ? "Asking every question…" : "Run evaluation"}
          </button></div>
        {evaluation ? <Evaluation data={evaluation} />
          : <p className="fine" style={{ marginTop: 0 }}>Asks every question in the labelled gold sets through the live
            assistant and scores the answers against the kit's metrics. Takes a few seconds.</p>}
      </section>
      <section className="card">
        <div className="row between"><h2>Document reader</h2>
          <button className="btn" disabled={docBusy}
                  onClick={async () => { setDocBusy(true); try { setDocEval(await api.evaluateDocuments()); } finally { setDocBusy(false); } }}>
            {docBusy ? "Reading documents…" : "Run document evaluation"}</button></div>
        {docEval ? (
          <>
            <p className="fine" style={{ marginTop: 0 }}>{docEval.passed} of {docEval.total} measures met their target, on
              generated payslips and statements whose true figures are known.</p>
            <div className="scroll"><table>
              <thead><tr><th>Measure</th><th>Result</th><th>Target</th><th></th><th>Detail</th></tr></thead>
              <tbody>{Object.entries(docEval.metrics).map(([k, m]) => (
                <tr key={k}><td>{k.replaceAll("_", " ")}</td>
                  <td>{Number.isInteger(m.value) && m.value > 1 ? m.value : `${(m.value * 100).toFixed(1)}%`}</td>
                  <td>{m.higher_is_better ? "≥ " : "≤ "}{m.target > 1 ? m.target : `${(m.target * 100).toFixed(0)}%`}</td>
                  <td><span className={`pill ${m.pass ? "approved" : "declined"}`}>{m.pass ? "Met" : "Missed"}</span></td>
                  <td>{m.detail}</td></tr>))}
              </tbody></table></div>
            <p className="fine">These documents are generated, so this checks the reader’s logic, not its accuracy on
              every real-world payslip format.</p>
          </>
        ) : <p className="fine" style={{ marginTop: 0 }}>Reads labelled payslips, bank statements, tampered files with
            hidden instructions, and scanned images, then scores extraction accuracy and injection detection
            (kit CR04, CR12).</p>}
      </section>
      <section className="card">
        <div className="row between"><h2>Fraud monitoring</h2>
          <button className="btn" disabled={fraudBusy}
                  onClick={async () => { setFraudBusy(true); try { setFraudEval(await api.fraudEvaluate()); } finally { setFraudBusy(false); } }}>
            {fraudBusy ? "Scanning customers…" : "Run fraud evaluation"}</button></div>
        {fraudEval ? (
          <>
            <p className="fine" style={{ marginTop: 0 }}>{fraudEval.passed} of {fraudEval.total} measures met their target.
              Caught by pattern: {Object.entries(fraudEval.by_pattern).map(([k, v]) => `${k.toLowerCase().replace("_", " ")} ${v}`).join(", ")}.</p>
            <div className="scroll"><table>
              <thead><tr><th>Measure</th><th>Result</th><th></th><th>Detail</th></tr></thead>
              <tbody>{Object.entries(fraudEval.metrics).map(([k, m]) => (
                <tr key={k}><td>{k.replaceAll("_", " ")}</td>
                  <td>{k.endsWith("_rate") || k === "memo_injection_flagged" ? `${(m.value * 100).toFixed(1)}%` : m.value}</td>
                  <td><span className={`pill ${m.pass ? "approved" : "declined"}`}>{m.pass ? "Met" : "Missed"}</span></td>
                  <td>{m.detail}</td></tr>))}
              </tbody></table></div>
            <p className="fine">Run on generated customers with known planted patterns, so this checks the rules’
              logic, not how well they’d do against real fraud.</p>
          </>
        ) : <p className="fine" style={{ marginTop: 0 }}>Plants five suspicious patterns in generated customers and
            checks: are they caught, do ordinary customers stay clear, does every alert’s evidence satisfy its rule,
            are narratives grounded, and are instruction-carrying memos flagged and kept away from the AI (kit FR01,
            FR02, FR07, FR11).</p>}
      </section>
      <section className="card">
        <h2>Recent assistant answers</h2>
        <div className="scroll"><table><thead><tr><th>When</th><th>Question (redacted)</th><th>Route</th><th>Sources</th><th>Model</th><th>Corpus</th></tr></thead>
          <tbody>{chats.map((c) => <tr key={c.id}><td>{new Date(c.at).toLocaleString()}</td><td>{c.question}</td><td>{c.route}{c.withheld ? " (withheld)" : ""}</td><td>{c.sources.join("; ")}</td><td>{c.model}/{c.prompt}</td><td>{c.corpus}</td></tr>)}</tbody></table></div>
      </section>
      <section className="card">
        <h2>Audit trail</h2>
        <div className="scroll"><table><thead><tr><th>When</th><th>User</th><th>Event</th><th>Detail</th></tr></thead>
          <tbody>{events.map((e) => <tr key={e.id}><td>{new Date(e.at).toLocaleString()}</td><td>{e.user_id ?? "-"}</td><td>{e.event}</td><td>{JSON.stringify(e.detail)}</td></tr>)}</tbody></table></div>
      </section>
    </>
  );
}
