import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api.js";

export function Forgot() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [canEmail, setCanEmail] = useState(true);
  useEffect(() => { api.providers().then((p) => setCanEmail(p.email !== false)).catch(() => {}); }, []);
  const submit = async (e) => {
    e.preventDefault(); setErr(""); setBusy(true);
    try { setSent((await api.forgot(email)).message); } catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
  return (
    <form className="card narrow" onSubmit={submit}>
      <h1>Reset your password</h1>
      {!canEmail ? <p className="note" role="status">This site can’t send email yet, so password reset links aren’t
        available. If you signed up with Google, use Continue with Google on the sign-in page.</p> : sent ? <p className="rule y" role="status">{sent}</p> : (
        <>
          <p>Enter the email you signed up with and we’ll send you a link.</p>
          <label htmlFor="e">Email</label>
          <input id="e" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" />
          {err && <p className="err" role="alert">{err}</p>}
          <button className="btn" disabled={busy} style={{ width: "100%" }}>{busy ? "Sending…" : "Send the link"}</button>
        </>)}
      <p className="fine"><Link to="/login">Back to sign in</Link></p>
    </form>
  );
}

export function Reset() {
  const go = useNavigate();
  // The token travels in the URL fragment (#token=...), which browsers never send to a server, so it can't end up
  // in any request log.
  const token = new URLSearchParams(window.location.hash.slice(1)).get("token") || "";
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [canEmail, setCanEmail] = useState(true);
  useEffect(() => { api.providers().then((p) => setCanEmail(p.email !== false)).catch(() => {}); }, []);
  const submit = async (e) => {
    e.preventDefault(); setErr(""); setBusy(true);
    try {
      await api.resetPassword(token, pw);
      history.replaceState(null, "", "/reset");  // drop the spent token from the address bar
      go("/login?reset=done");
    } catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
  if (!token) return (
    <section className="card narrow"><h1>Reset your password</h1>
      <p className="err">This link is incomplete. Open the link from your email again, or ask for a new one.</p>
      <Link className="btn" to="/forgot">Ask for a new link</Link></section>);
  return (
    <form className="card narrow" onSubmit={submit}>
      <h1>Choose a new password</h1>
      <label htmlFor="p">New password</label>
      <input id="p" type="password" value={pw} onChange={(e) => setPw(e.target.value)} required minLength={10}
             maxLength={72} autoComplete="new-password" />
      <p className="fine">At least 10 characters, with a letter and a number. You’ll be signed out everywhere else.</p>
      {err && <p className="err" role="alert">{err}</p>}
      {err.includes("expired") && <Link to="/forgot">Ask for a new link</Link>}
      <button className="btn" disabled={busy} style={{ width: "100%" }}>{busy ? "Saving…" : "Save new password"}</button>
    </form>
  );
}
