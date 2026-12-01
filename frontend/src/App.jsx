import { createContext, useContext, useEffect, useState } from "react";
import { Link, NavLink, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { api } from "./api.js";
import { Login, Register } from "./pages/AuthPages.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Apply from "./pages/Apply.jsx";
import Decision from "./pages/Decision.jsx";
import Assistant from "./pages/Assistant.jsx";
import Grievances from "./pages/Grievances.jsx";
import Auditor from "./pages/Auditor.jsx";
import ModelCard from "./pages/ModelCard.jsx";
import Admin from "./pages/Admin.jsx";
import Reviews from "./pages/Reviews.jsx";
import Fraud from "./pages/Fraud.jsx";
import Privacy from "./pages/Privacy.jsx";
import Monitoring from "./pages/Monitoring.jsx";
import { Forgot, Reset } from "./pages/Reset.jsx";

const Auth = createContext(null);
export const useAuth = () => useContext(Auth);

function Guard({ roles, children }) {
  const { user } = useAuth();
  if (!user) return <Navigate to="/login" replace />;
  if (roles && !roles.includes(user.role)) return <Navigate to="/" replace />;
  return children;
}

function Nav() {
  const { user, setUser } = useAuth();
  const go = useNavigate();
  const staff = user && ["auditor", "admin"].includes(user.role);
  const isAdmin = user && user.role === "admin";
  const canReview = user && ["reviewer", "admin"].includes(user.role);
  const out = async () => { await api.logout(); setUser(null); go("/login"); };
  return (
    <header className="nav">
      <Link to="/" className="brand">Timber</Link>
      {user && (
        <nav aria-label="Main">
          <NavLink to="/" end>Home</NavLink>
          <NavLink to="/apply">Apply</NavLink>
          <NavLink to="/assistant">Ask</NavLink>
          <NavLink to="/grievances">Help</NavLink>
          <NavLink to="/privacy">My data</NavLink>
          {canReview && <NavLink to="/reviews">Reviews</NavLink>}
          {canReview && <NavLink to="/fraud">Fraud</NavLink>}
          {staff && <NavLink to="/auditor">Auditor</NavLink>}
          {staff && <NavLink to="/model">Model</NavLink>}
          {staff && <NavLink to="/monitoring">Monitoring</NavLink>}
          {isAdmin && <NavLink to="/admin">Admin</NavLink>}
        </nav>
      )}
      <div className="who">
        {user ? (<><span>{user.full_name}</span><button className="ghost" onClick={out}>Sign out</button></>) : (<Link to="/login">Sign in</Link>)}
      </div>
    </header>
  );
}

export default function App() {
  const [user, setUser] = useState(undefined);
  useEffect(() => { api.me().then(setUser).catch(() => setUser(null)); }, []);
  if (user === undefined) return <p className="center">Loading…</p>;
  return (
    <Auth.Provider value={{ user, setUser }}>
      <Nav />
      <main className="w">
        <p className="note" role="note">Prototype with sample policies and made-up data, not a real bank. You’re dealing with automated systems, and you can ask for a person at any time.</p>
        <Routes>
          <Route path="/login" element={user ? <Navigate to="/" /> : <Login />} />
          <Route path="/register" element={user ? <Navigate to="/" /> : <Register />} />
          <Route path="/forgot" element={user ? <Navigate to="/" /> : <Forgot />} />
          <Route path="/reset" element={<Reset />} />
          <Route path="/" element={<Guard><Dashboard /></Guard>} />
          <Route path="/apply" element={<Guard><Apply /></Guard>} />
          <Route path="/applications/:id" element={<Guard><Decision /></Guard>} />
          <Route path="/assistant" element={<Guard><Assistant /></Guard>} />
          <Route path="/grievances" element={<Guard><Grievances /></Guard>} />
          <Route path="/privacy" element={<Guard><Privacy /></Guard>} />
          <Route path="/auditor" element={<Guard roles={["auditor", "admin"]}><Auditor /></Guard>} />
          <Route path="/model" element={<Guard roles={["auditor", "admin"]}><ModelCard /></Guard>} />
          <Route path="/monitoring" element={<Guard roles={["auditor", "admin"]}><Monitoring /></Guard>} />
          <Route path="/reviews" element={<Guard roles={["reviewer", "admin"]}><Reviews /></Guard>} />
          <Route path="/fraud" element={<Guard roles={["reviewer", "admin"]}><Fraud /></Guard>} />
          <Route path="/admin" element={<Guard roles={["admin"]}><Admin /></Guard>} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </main>
    </Auth.Provider>
  );
}
