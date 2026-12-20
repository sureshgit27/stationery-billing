// Store only a request UUID, no passwords, tokens, cart or personal/payment data.
// A single unresolved operation per user per browser is intentionally blocking.
export const pendingKey = (userId, kind) =>
  "stationery:pending:" + userId + ":" + kind;
export function getPending(storage, userId, kind) {
  return storage.getItem(pendingKey(userId, kind));
}
export function beginPending(storage, userId, kind, id) {
  if (getPending(storage, userId, kind))
    throw Error("An earlier operation must be reconciled before continuing.");
  storage.setItem(pendingKey(userId, kind), id);
  if (getPending(storage, userId, kind) !== id)
    throw Error("Unable to preserve the request ID.");
}
export function clearPending(storage, userId, kind, id) {
  if (getPending(storage, userId, kind) === id)
    storage.removeItem(pendingKey(userId, kind));
}
// Validation/authorization responses are known pre-commit in these API routes.
// Conflict, server errors, timeouts and cancellations require explicit reconciliation.
export const definitiveRejection = (status) =>
  [400, 401, 403, 404, 422].includes(status);
