import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api.js";
import { useAuth } from "../App.jsx";

const GOOGLE_ERRORS = {
  cancelled: "Google sign-in was cancelled. You can try again or use your email and password.",
  state: "That sign-in link had expired. Please start again.",
  unverified: "Google hasn’t verified that email address, so we can’t use it to sign in.",
  google_unavailable: "Google didn’t respond. Please try again in a moment.",
  suspended: "This account has been suspended. Please contact support.",
};

function GoogleButton() {
  return (
    <a className="google" href="/api/auth/google/start">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path fill="#4285F4" d="M23.5 12.3c0-.9-.1-1.5-.2-2.2H12v4h6.6c-.1 1.1-.9 2.8-2.5 3.9l3.8 3c2.3-2.1 3.6-5.2 3.6-8.7z" />
        <path fill="#34A853" d="M12 24c3.2 0 6-1.1 8-2.9l-3.8-3c-1 .7-2.4 1.2-4.2 1.2-3.2 0-5.9-2.1-6.8-5l-4 3.1C3.2 21.3 7.3 24 12 24z" />
        <path fill="#FBBC05" d="M5.2 14.3c-.2-.7-.4-1.5-.4-2.3s.1-1.6.4-2.3l-4-3.1C.4 8.1 0 10 0 12s.4 3.9 1.2 5.4l4-3.1z" />
        <path fill="#EA4335" d="M12 4.7c2.3 0 3.8.9 4.7 1.8l3.4-3.3C18 1.2 15.2 0 12 0 7.3 0 3.2 2.7 1.2 6.6l4 3.1c1-2.9 3.6-5 6.8-5z" />
      </svg>
      Continue with Google
    </a>
  );
}

function AuthForm({ mode }) {
  const { setUser } = useAuth();
  const go = useNavigate();
  const [params] = useSearchParams();
  const [f, setF] = useState({ full_name: "", email: "", password: "" });
  const [err, setErr] = useState(GOOGLE_ERRORS[params.get("error")] || "");
  const resetDone = params.get("reset") === "done";
  const [busy, setBusy] = useState(false);
  const [google, setGoogle] = useState(false);
  const reg = mode === "register";

  useEffect(() => { api.providers().then((p) => setGoogle(p.google)).catch(() => {}); }, []);

  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const submit = async (e) => {
    e.preventDefault(); setErr(""); setBusy(true);
    try {
      const u = reg ? await api.register(f) : await api.login({ email: f.email, password: f.password });
      setUser(u); go("/");
    } catch (x) { setErr(x.message); } finally { setBusy(false); }
  };

  return (
    <section className="card narrow">
      <h1>{reg ? "Open an account" : "Sign in"}</h1>
      <p className="fine" style={{ marginTop: 0 }}>
        {reg ? "A few details, and you can apply for a loan and ask questions." : "Welcome back."}
      </p>
      {resetDone && <p className="rule y" role="status">Password changed. Sign in with your new password.</p>}
      {err && <p className="err" role="alert">{err}</p>}
      {google && (<><GoogleButton /><div className="or">or use your email</div></>)}
      <form onSubmit={submit}>
        {reg && (<>
          <label htmlFor="n">Full name</label>
          <input id="n" value={f.full_name} onChange={set("full_name")} required minLength={2} autoComplete="name" />
        </>)}
        <label htmlFor="e">Email</label>
        <input id="e" type="email" value={f.email} onChange={set("email")} required autoComplete="email" />
        <label htmlFor="p">Password</label>
        <input id="p" type="password" value={f.password} onChange={set("password")} required
               minLength={reg ? 10 : 1} maxLength={72} autoComplete={reg ? "new-password" : "current-password"} />
        {reg ? <p className="fine">At least 10 characters, with a letter and a number.</p>
             : <p className="fine"><Link to="/forgot">Forgotten your password?</Link></p>}
        <button className="btn" disabled={busy} style={{ width: "100%" }}>
          {busy ? "One moment…" : reg ? "Create account" : "Sign in"}
        </button>
      </form>
      <p className="fine">
        {reg ? <>Already have an account? <Link to="/login">Sign in</Link></> : <>New here? <Link to="/register">Open an account</Link></>}
      </p>
    </section>
  );
}

export const Login = () => <AuthForm mode="login" />;
export const Register = () => <AuthForm mode="register" />;
