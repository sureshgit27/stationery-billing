import React, { useEffect, useState, useRef } from "react";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  X,
  Inbox,
  LoaderCircle,
} from "lucide-react";
import { api, errorMessage } from "../services/api";
export function useResource(path, params = {}, version = 0) {
  const key = JSON.stringify(params),
    requestKey = JSON.stringify([path, key, version]),
    [state, setState] = useState({
      data: null,
      error: "",
      loading: !!path,
      requestKey,
    });
  useEffect(() => {
    if (!path) {
      setState({ data: null, error: "", loading: false, requestKey });
      return;
    }
    const controller = new AbortController();
    let active = true;
    setState({ data: null, error: "", loading: true, requestKey });
    api
      .get(path, { params: JSON.parse(key), signal: controller.signal })
      .then((data) => {
        if (active) setState({ data, error: "", loading: false, requestKey });
      })
      .catch((e) => {
        if (active)
          setState({
            data: null,
            error: errorMessage(e),
            loading: false,
            requestKey,
          });
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [path, key, version]);
  return state.requestKey === requestKey
    ? state
    : { data: null, error: "", loading: !!path };
}
export function ErrorBox({ children }) {
  return children ? (
    <div className="notice error" role="alert">
      <AlertCircle size={18} />
      <span>{children}</span>
    </div>
  ) : null;
}
export function Notice({ children }) {
  return (
    <div className="notice" role="status">
      {children}
    </div>
  );
}
export function Loading() {
  return (
    <div className="empty">
      <LoaderCircle className="animate-spin" size={23} />
      <span>Loading records…</span>
    </div>
  );
}
export function Empty({ text = "No records found." }) {
  return (
    <div className="empty">
      <Inbox size={30} />
      <span>{text}</span>
    </div>
  );
}
export function Resource({ state, children }) {
  if (state.loading) return <Loading />;
  if (state.error) return <ErrorBox>{state.error}</ErrorBox>;
  return state.data != null ? children(state.data) : null;
}
export function PageHeader({ title, description, children }) {
  return (
    <div className="page-heading">
      <div>
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      <div className="actions">{children}</div>
    </div>
  );
}
export function Button({ children, variant = "primary", ...props }) {
  return (
    <button type="button" className={"btn " + variant} {...props}>
      {children}
    </button>
  );
}
export function Refresh({ onClick }) {
  return (
    <Button variant="secondary" onClick={onClick} aria-label="Refresh">
      <RefreshCw size={16} /> Refresh
    </Button>
  );
}
export function Field({ label, children, hint }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  );
}
export function Badge({ children, tone = "neutral" }) {
  return <span className={"pill " + tone}>{children}</span>;
}
export function Table({ columns, rows, rowKey = "id", empty }) {
  return rows?.length ? (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {columns.map((c, i) => (
              <th key={i}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r[rowKey] ?? i}>
              {columns.map((c, j) => (
                <td key={j}>{c.render ? c.render(r) : (r[c.key] ?? "—")}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  ) : (
    <Empty text={empty} />
  );
}
export function Pagination({ data, page, setPage }) {
  return (
    <div className="pagination">
      <span>
        {data.total ?? data.open_invoice_count ?? 0} records · Page {page} of{" "}
        {Math.max(1, data.total_pages || 0)}
      </span>
      <div className="actions">
        <Button
          variant="secondary"
          disabled={page <= 1}
          onClick={() => setPage(page - 1)}
        >
          <ChevronLeft size={16} /> Previous
        </Button>
        <Button
          variant="secondary"
          disabled={page >= (data.total_pages || 0)}
          onClick={() => setPage(page + 1)}
        >
          Next <ChevronRight size={16} />
        </Button>
      </div>
    </div>
  );
}
export function Modal({
  title,
  children,
  onClose,
  wide = false,
  busy = false,
}) {
  const ref = useRef(null),
    onCloseRef = useRef(onClose),
    busyRef = useRef(busy);
  onCloseRef.current = onClose;
  busyRef.current = busy;
  useEffect(() => {
    const previous = document.activeElement;
    const modal = ref.current;
    const getFocusable = () =>
      Array.from(
        modal.querySelectorAll(
          "button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),a[href]",
        ),
      ).filter((x) => x.getClientRects().length);
    (
      modal.querySelector(
        "input:not(:disabled),textarea:not(:disabled),select:not(:disabled)",
      ) || getFocusable()[0]
    )?.focus();
    const handler = (e) => {
      if (Array.from(document.querySelectorAll(".modal")).at(-1) !== modal)
        return;
      if (e.key === "Escape" && !busyRef.current) {
        e.preventDefault();
        onCloseRef.current();
      }
      if (e.key === "Tab") {
        const items = getFocusable();
        if (!items.length) return;
        if (e.shiftKey && document.activeElement === items[0]) {
          e.preventDefault();
          items.at(-1).focus();
        } else if (!e.shiftKey && document.activeElement === items.at(-1)) {
          e.preventDefault();
          items[0].focus();
        }
      }
    };
    document.addEventListener("keydown", handler);
    return () => {
      document.removeEventListener("keydown", handler);
      if (previous?.isConnected) previous.focus();
    };
  }, []);

  return (
    <div
      className="modal-shade"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <section
        ref={ref}
        className={"modal " + (wide ? "wide" : "")}
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <header>
          <h2>{title}</h2>
          <Button
            variant="ghost"
            aria-label="Close"
            disabled={busy}
            onClick={onClose}
          >
            <X size={21} />
          </Button>
        </header>
        {children}
      </section>
    </div>
  );
}
export function Metric({ label, value, sub, icon: Icon, tone = "green" }) {
  return (
    <div className="metric">
      <div className="metric-top">
        <span>{label}</span>
        {Icon && (
          <span className={"metric-icon " + tone}>
            <Icon size={20} />
          </span>
        )}
      </div>
      <strong>{value}</strong>
      {sub && <small>{sub}</small>}
    </div>
  );
}
