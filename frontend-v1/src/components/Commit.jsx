import React, { useRef, useState, useEffect } from "react";
import { api, errorMessage } from "../services/api";
import {
  beginPending,
  clearPending,
  getPending,
  definitiveRejection,
  pendingKey,
} from "../utils/pending";
import { Button, Notice, ErrorBox } from "./Common";
export function useCommit(
  user,
  kind,
  postPath,
  lookupPath,
  idField,
  onSuccess,
) {
  const [pending, setPending] = useState(() => {
      try {
        return getPending(localStorage, user.id, kind);
      } catch {
        return null;
      }
    }),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const request = useRef(null),
    inFlight = useRef(false);
  useEffect(() => {
    const fn = (e) => {
      if (e.key === pendingKey(user.id, kind)) setPending(e.newValue);
    };
    window.addEventListener("storage", fn);
    return () => window.removeEventListener("storage", fn);
  }, [user.id, kind]);
  const clear = (id) => {
    clearPending(localStorage, user.id, kind, id);
    setPending(null);
    request.current = null;
  };
  const finish = (id, data) => {
    clear(id);
    onSuccess(data);
  };
  async function run(id, payload, retry = false) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      if (!retry) {
        beginPending(localStorage, user.id, kind, id);
        request.current = payload;
        setPending(id);
      } else if (getPending(localStorage, user.id, kind) !== id)
        throw Error("Stored request ID changed. Reconcile before retrying.");
      const data = await api.post(postPath, payload);
      finish(id, data);
    } catch (e) {
      if (
        !retry &&
        request.current === payload &&
        definitiveRejection(e.response?.status)
      ) {
        clear(id);
      }
      setError(e.response ? errorMessage(e) : e.message || errorMessage(e));
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }
  function commit(payload) {
    if (pending || inFlight.current) return;
    const id = crypto.randomUUID();
    return run(id, { ...payload, [idField]: id });
  }
  async function lookup() {
    if (inFlight.current || !pending) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      const data = await api.get(lookupPath + "/" + pending);
      finish(pending, data);
    } catch (e) {
      setError(
        e.response?.status === 404
          ? "No saved record found yet. Wait and check again, or retry the identical request if available. Do not create a new sale/return until reconciled."
          : errorMessage(e),
      );
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }
  function abandon() {
    if (!pending || inFlight.current) return;
    if (
      window.confirm(
        "Only continue if an administrator has verified that no record exists for this exact request ID and no previous request can still commit. Clear this unresolved request ID?",
      )
    ) {
      try {
        clear(pending);
        setError("");
      } catch (e) {
        setError(e.message);
      }
    }
  }
  return {
    pending,
    busy,
    error,
    commit,
    lookup,
    retry: request.current ? () => run(pending, request.current, true) : null,
    abandon,
  };
}
export function PendingNotice({ operation }) {
  return (
    <>
      {operation.pending && (
        <div className="panel pending">
          <Notice>
            <strong>Unresolved transaction</strong>
            <br />
            Check the exact request ID before creating another transaction.
            <br />
            <code>{operation.pending}</code>
          </Notice>
          <div className="actions">
            <Button
              variant="secondary"
              disabled={operation.busy}
              onClick={operation.lookup}
            >
              Check saved record
            </Button>
            {operation.retry && (
              <Button
                variant="secondary"
                disabled={operation.busy}
                onClick={operation.retry}
              >
                Retry same request
              </Button>
            )}
            <Button
              variant="danger"
              disabled={operation.busy}
              onClick={operation.abandon}
            >
              Clear after manual reconciliation
            </Button>
          </div>
        </div>
      )}
      <ErrorBox>{operation.error}</ErrorBox>
    </>
  );
}
