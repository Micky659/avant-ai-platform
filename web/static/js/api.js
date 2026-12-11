// API client. Model settings travel as request headers; keys stay in this tab's sessionStorage.
import { settings } from "./settings.js";

function headers(extra = {}) {
  const s = settings.get();
  const hd = { ...extra };
  if (s.mode === "simulation") hd["x-avant-provider"] = "simulation";
  else if (s.mode === "demo") hd["x-avant-provider"] = "demo";
  else {
    hd["x-avant-provider"] = s.provider;
    if (s.apiKey) hd["x-avant-key"] = s.apiKey;
    if (s.model) hd["x-avant-model"] = s.model;
    if (s.baseUrl) hd["x-avant-base-url"] = s.baseUrl;
  }
  if (s.embedProvider && s.embedProvider !== "none") {
    hd["x-avant-embed-provider"] = s.embedProvider;
    if (s.embedKey) hd["x-avant-embed-key"] = s.embedKey;
  }
  return hd;
}

export class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

async function call(method, path, body, isForm = false) {
  const opts = { method, headers: headers(isForm ? {} : { "Content-Type": "application/json" }), credentials: "same-origin" };
  if (body !== undefined) opts.body = isForm ? body : JSON.stringify(body);
  const r = await fetch(path, opts);
  let data = null;
  try { data = await r.json(); } catch { /* empty body */ }
  if (!r.ok) {
    let msg = data?.detail ?? r.statusText;
    if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join("; ");
    throw new ApiError(r.status, msg);
  }
  return data;
}

export const api = {
  get: (p) => call("GET", p),
  post: (p, b) => call("POST", p, b ?? {}),
  put: (p, b) => call("PUT", p, b),
  del: (p) => call("DELETE", p),
  upload: (p, form) => call("POST", p, form, true),
  async job(jid, onProgress) {
    for (;;) {
      const j = await call("GET", `/api/jobs/${jid}`);
      if (j.status === "done") return j.result;
      if (j.status === "failed") throw new ApiError(500, j.error || "The job failed.");
      onProgress && onProgress(j.progress);
      await new Promise((r) => setTimeout(r, 700));
    }
  },
};

let configCache = null;
export async function config(refresh = false) {
  if (!configCache || refresh) configCache = await api.get("/api/config");
  return configCache;
}
