import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, inr } from "../api.js";
import { useAuth } from "../App.jsx";

export default function Dashboard() {
  const { user } = useAuth();
  const [apps, setApps] = useState(null);
  useEffect(() => { api.applications().then(setApps).catch(() => setApps([])); }, []);
  return (
    <>
      <h1>Hello, {user.full_name.split(" ")[0]}</h1>
      <div className="grid2">
        <section className="card">
          <h2>Your loan applications</h2>
          {apps === null ? <p>Loading…</p> : apps.length === 0 ? <p className="fine">You haven’t applied yet.</p> : (
            <ul className="list">
              {apps.map((a) => (
                <li key={a.id}>
                  <Link to={`/applications/${a.id}`}>Application #{a.id}: {inr(a.loan_amount)} over {a.tenure_months} months</Link>
                  {a.review_status === "pending" ? <span className="pill">Being reviewed</span> :
                    <span className={`pill ${a.final_outcome}`}>{a.final_outcome === "approved" ? "Approved" : "Declined"}</span>}
                </li>
              ))}
            </ul>
          )}
          <Link className="btn" to="/apply">Start a new application</Link>
        </section>
        <section className="card">
          <h2>Need an answer?</h2>
          <p>Ask about charges, loans, cards or complaints. Every answer shows what it was based on.</p>
          <Link className="btn" to="/assistant">Ask a question</Link>
        </section>
      </div>
    </>
  );
}
