import axios from "axios";
export const api = axios.create({
  baseURL: "/api",
  timeout: 20000,
  headers: { Accept: "application/json" },
});
let token = null;
export function setToken(next) {
  token = next;
}
api.interceptors.request.use((config) => {
  if (token) config.headers.Authorization = "Bearer " + token;
  return config;
});
api.interceptors.response.use(
  (response) => response.data,
  (error) => {
    const sent =
      error.config?.headers?.get?.("Authorization") ??
      error.config?.headers?.Authorization;
    if (error.response?.status === 401 && token && sent === "Bearer " + token) {
      token = null;
      window.dispatchEvent(new Event("stationery:unauthorized"));
    }
    return Promise.reject(error);
  },
);
export function errorMessage(e) {
  const detail = e?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((d) =>
        [d.loc?.filter((x) => !["body", "query"].includes(x)).join("."), d.msg]
          .filter(Boolean)
          .join(": "),
      )
      .join("; ");
  if (e?.code === "ERR_CANCELED") return "";
  if (!e?.response)
    return "Connection unavailable or request timed out. Check the backend server before retrying.";
  return "Request failed (" + e.response.status + ").";
}
