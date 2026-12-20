import React, { useEffect, useState } from "react";
import {
  LayoutDashboard,
  ShoppingCart,
  Package,
  Layers,
  Users,
  Boxes,
  ReceiptText,
  Undo2,
  ChartNoAxesCombined,
  ShieldCheck,
  Menu,
  LogOut,
  BookOpen,
  LockKeyhole,
  ArrowRight,
  Eye,
  EyeOff,
  KeyRound,
} from "lucide-react";
import { api, setToken, errorMessage } from "./services/api";
import { Button, Field, ErrorBox, Modal } from "./components/Common";
import Dashboard from "./pages/Dashboard";
import POS from "./pages/POS";
import { Products, Categories, Customers, UsersPage } from "./pages/Masters";
import Inventory from "./pages/Inventory";
import { Invoices, Returns } from "./pages/Transactions";
import Reports from "./pages/Reports";
const nav = [
  ["dashboard", "Overview", LayoutDashboard, true],
  ["pos", "Point of sale", ShoppingCart, false],
  ["invoices", "Invoices", ReceiptText, false],
  ["returns", "Returns", Undo2, true],
  ["products", "Products", Package, false],
  ["categories", "Categories", Layers, false],
  ["inventory", "Inventory", Boxes, true],
  ["customers", "Customers", Users, false],
  ["reports", "Reports", ChartNoAxesCombined, true],
  ["users", "User management", ShieldCheck, true],
];
function Login({ onLogin, notice }) {
  const [username, setUsername] = useState(""),
    [password, setPassword] = useState(""),
    [show, setShow] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const data = await api.post("/auth/login", { username, password });
      setPassword("");
      onLogin(data);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="login-layout">
      <section className="login-art">
        <div className="brand">
          <span className="brand-icon">
            <BookOpen size={27} />
          </span>
          <span>
            Stationery<span className="brand-tail">Billing</span>
          </span>
        </div>
        <div className="art-body">
          <div className="art-icon">
            <ShoppingCart size={80} strokeWidth={1.25} />
            <Package size={50} strokeWidth={1.4} />
          </div>
          <h1>Everything your shop needs, in one place.</h1>
          <p>Fast checkout, track inventory, and manage your daily business.</p>
          <div className="art-rule" />
        </div>
        <span className="art-foot">Stationery Billing · Shop workspace</span>
      </section>
      <section className="login-main">
        <form className="login-form" onSubmit={submit}>
          <span className="login-icon">
            <LockKeyhole size={26} />
          </span>
          <h1>Welcome back</h1>
          <p>Sign in to your shop workspace.</p>
          <ErrorBox>{error || notice}</ErrorBox>
          <Field label="Username">
            <input
              required
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="Enter username"
            />
          </Field>
          <Field label="Password">
            <div className="password">
              <input
                required
                autoComplete="current-password"
                type={show ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter password"
              />
              <button
                type="button"
                aria-label={show ? "Hide password" : "Show password"}
                onClick={() => setShow(!show)}
              >
                {show ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
            </div>
          </Field>
          <button className="btn primary login-submit" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"} <ArrowRight size={18} />
          </button>
          <small className="muted">
            Access is restricted to authorized shop staff.
          </small>
        </form>
      </section>
    </main>
  );
}
function Password({ close, logout }) {
  const [old, setOld] = useState(""),
    [next, setNext] = useState(""),
    [again, setAgain] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function submit(e) {
    e.preventDefault();
    setError("");
    if (next !== again) {
      setError("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await api.post("/auth/change-password", {
        current_password: old,
        new_password: next,
      });
      logout("Password updated. Please sign in again.");
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal title="Change password" onClose={close} busy={busy}>
      <form className="modal-body" onSubmit={submit}>
        <ErrorBox>{error}</ErrorBox>
        <Field label="Current password">
          <input
            type="password"
            autoComplete="current-password"
            required
            value={old}
            onChange={(e) => setOld(e.target.value)}
          />
        </Field>
        <Field label="New password" hint="15–128 characters">
          <input
            type="password"
            autoComplete="new-password"
            required
            minLength={15}
            maxLength={128}
            value={next}
            onChange={(e) => setNext(e.target.value)}
          />
        </Field>
        <Field label="Confirm new password">
          <input
            type="password"
            autoComplete="new-password"
            required
            value={again}
            onChange={(e) => setAgain(e.target.value)}
          />
        </Field>
        <button className="btn primary" disabled={busy}>
          Update password
        </button>
      </form>
    </Modal>
  );
}
export default function App() {
  const [user, setUser] = useState(null),
    [notice, setNotice] = useState(""),
    [page, setPage] = useState("dashboard"),
    [open, setOpen] = useState(false),
    [password, setPassword] = useState(false),
    [invoiceId, setInvoiceId] = useState(null);
  function logout(reason = "") {
    setToken(null);
    setUser(null);
    setNotice(reason);
    setOpen(false);
    setPassword(false);
    setInvoiceId(null);
  }
  useEffect(() => {
    const fn = () =>
      logout(
        "Session expired or account access changed. Please sign in again.",
      );
    window.addEventListener("stationery:unauthorized", fn);
    return () => window.removeEventListener("stationery:unauthorized", fn);
  }, []);
  const allowed = (key) =>
    nav.some((n) => n[0] === key && (!n[3] || user?.role === "admin"));
  function navigate(key) {
    if (!allowed(key)) return;
    setPage(key);
    setOpen(false);
    window.location.hash = key;
  }
  function login(data) {
    setToken(data.access_token);
    setUser(data.user);
    setNotice("");
    const key = nav.some(
      (n) =>
        n[0] === location.hash.slice(1) &&
        (!n[3] || data.user.role === "admin"),
    )
      ? location.hash.slice(1)
      : data.user.role === "admin"
        ? "dashboard"
        : "pos";
    setPage(key);
    location.hash = key;
  }
  useEffect(() => {
    if (!user) return;
    const fn = () => {
      const key = location.hash.slice(1);
      if (allowed(key)) setPage(key);
    };
    window.addEventListener("hashchange", fn);
    return () => window.removeEventListener("hashchange", fn);
  }, [user]);
  if (!user) return <Login onLogin={login} notice={notice} />;
  const admin = user.role === "admin",
    goReturn = (id) => {
      setInvoiceId(id);
      navigate("returns");
    };
  const views = {
    dashboard: <Dashboard navigate={navigate} />,
    pos: <POS user={user} />,
    invoices: <Invoices admin={admin} goReturn={goReturn} />,
    returns: <Returns user={user} initialInvoiceId={invoiceId} />,
    products: <Products admin={admin} />,
    categories: <Categories admin={admin} />,
    inventory: <Inventory />,
    customers: <Customers admin={admin} />,
    reports: <Reports />,
    users: <UsersPage user={user} />,
  };
  return (
    <div className="app-layout">
      <aside className={"sidebar " + (open ? "is-open" : "")}>
        <div className="brand">
          <span className="brand-icon">
            <BookOpen size={25} />
          </span>
          <span>
            Stationery<span className="brand-tail">Billing</span>
          </span>
        </div>
        <div className="shop-caption">SHOP WORKSPACE</div>
        <nav>
          {nav
            .filter((n) => !n[3] || admin)
            .map(([id, label, Icon]) => (
              <button
                type="button"
                key={id}
                aria-current={page === id ? "page" : undefined}
                className={page === id ? "selected" : ""}
                onClick={() => navigate(id)}
              >
                <Icon size={19} />
                <span>{label}</span>
              </button>
            ))}
        </nav>
        <div className="sidebar-foot">
          <span className="avatar">
            {user.username.slice(0, 2).toUpperCase()}
          </span>
          <div>
            <strong>{user.username}</strong>
            <small>{admin ? "Administrator" : "Cashier"}</small>
          </div>
          <button onClick={() => logout()} aria-label="Sign out">
            <LogOut size={19} />
          </button>
        </div>
      </aside>
      {open && (
        <button
          className="mobile-shade"
          onClick={() => setOpen(false)}
          aria-label="Close navigation"
        />
      )}
      <section className="main-area">
        <header className="topbar">
          <button
            className="mobile-toggle"
            onClick={() => setOpen(!open)}
            aria-label="Open navigation"
          >
            <Menu size={23} />
          </button>
          <span className="top-title">
            {nav.find((n) => n[0] === page)?.[1]}
          </span>
          <div className="top-actions">
            <span className="session">
              <i /> Signed in
            </span>
            <Button variant="ghost" onClick={() => setPassword(true)}>
              <KeyRound size={16} />
              <span className="hide-mobile">Password</span>
            </Button>
          </div>
        </header>
        <main className="content" key={page}>
          {allowed(page) ? views[page] : null}
        </main>
      </section>
      {password && (
        <Password close={() => setPassword(false)} logout={logout} />
      )}
    </div>
  );
}
