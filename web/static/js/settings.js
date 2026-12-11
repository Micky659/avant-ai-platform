// Model settings: simulation (no key), the hosted demo key, or the visitor's own key.
// Keys live in sessionStorage only (cleared when the tab closes) and are sent per request.
import { h, modal, field, toast, icon } from "./ui.js";

const KEY = "agora.settings";
const DEFAULTS = { mode: "simulation", provider: "anthropic", apiKey: "", model: "", baseUrl: "", embedProvider: "none", embedKey: "" };
const listeners = new Set();

export const PROVIDERS = {
  anthropic: { label: "Anthropic (Claude)", model: "claude-opus-5-5", note: "Official SDK, effort-level classes, refusal fallback enabled." },
  openai: { label: "OpenAI", model: "", note: "Name a chat model, e.g. one your account can use." },
  openrouter: { label: "OpenRouter", model: "", note: "Any model on OpenRouter, e.g. a Llama or Mistral model id." },
  groq: { label: "Groq", model: "", note: "Fast open models; name the model id." },
  together: { label: "Together AI", model: "", note: "Open models; name the model id." },
  custom: { label: "Custom OpenAI-compatible", model: "", note: "vLLM, LiteLLM, Ollama behind a public URL, etc." },
};

export const settings = {
  get() {
    try { return { ...DEFAULTS, ...JSON.parse(sessionStorage.getItem(KEY) || "{}") }; } catch { return { ...DEFAULTS }; }
  },
  set(v) {
    sessionStorage.setItem(KEY, JSON.stringify(v));
    listeners.forEach((f) => f(v));
  },
  onChange(f) { listeners.add(f); return () => listeners.delete(f); },
  label(s = settings.get()) {
    if (s.mode === "simulation") return { text: "Simulation mode", cls: "sim" };
    if (s.mode === "demo") return { text: "Demo key", cls: "demo" };
    return { text: `${PROVIDERS[s.provider]?.label.split(" ")[0] || s.provider} · your key`, cls: "own" };
  },
};

export function openSettings(cfg) {
  const s = settings.get();
  const demo = cfg?.demo || { enabled: false };
  let mode = s.mode;
  const modeCards = h("div", { class: "col" });
  const ownBox = h("div", {});

  const prov = h("select", { class: "select" }, Object.entries(PROVIDERS).map(([k, v]) =>
    h("option", { value: k, selected: k === s.provider }, v.label)));
  const key = h("input", { class: "input mono", type: "password", value: s.apiKey, placeholder: "sk-…", autocomplete: "off", spellcheck: "false" });
  const model = h("input", { class: "input mono", value: s.model, placeholder: PROVIDERS[s.provider].model || "model id (required)" });
  const base = h("input", { class: "input mono", value: s.baseUrl, placeholder: "https://your-endpoint/v1" });
  const baseField = field("Base URL", base, "Must be a public HTTPS endpoint that speaks the OpenAI chat-completions API.");
  const provNote = h("div", { class: "help" });
  const embProv = h("select", { class: "select" },
    [["none", "Local vectors (no key)"], ["openai", "OpenAI text-embedding-3-small"], ["jina", "Jina v3 (true late chunking)"]]
      .map(([k, l]) => h("option", { value: k, selected: k === s.embedProvider }, l)));
  const embKey = h("input", { class: "input mono", type: "password", value: s.embedKey, placeholder: "embedding key (optional)", autocomplete: "off" });

  const syncProv = () => {
    const p = PROVIDERS[prov.value];
    model.placeholder = p.model || "model id (required)";
    baseField.hidden = prov.value !== "custom";
    provNote.textContent = p.note;
  };
  prov.addEventListener("change", syncProv);
  syncProv();

  const card = (id, title, desc, extra, disabled = false) => h("label", {
    class: `method-card ${mode === id ? "sel" : ""}`, style: disabled ? { opacity: .55, cursor: "not-allowed" } : {},
  }, h("input", { type: "radio", name: "mode", value: id, checked: mode === id, disabled,
    onchange: () => { mode = id; draw(); } }),
  h("div", { class: "grow" }, h("div", { class: "t" }, title), h("div", { class: "d" }, desc), extra));

  function draw() {
    modeCards.replaceChildren(
      card("simulation", "Simulation (no key)",
        "Explore the whole workflow for free. A deterministic stand-in answers every agent from your own sources; output is extractive and labelled as simulated."),
      card("demo", "Try once with the demo key",
        demo.enabled ? `Real model (${demo.provider}${demo.model ? " · " + demo.model : ""}). Today you have ${demo.plans_left} plan(s) and ${demo.runs_left} run(s) left.`
          : "Not configured on this server.",
        null, !demo.enabled),
      card("own", "Use my own API key",
        "Anthropic, OpenAI, OpenRouter, Groq, Together or any OpenAI-compatible endpoint. The key stays in this browser tab and is sent only with your requests; the server never stores or logs it."),
    );
    ownBox.hidden = mode !== "own";
  }
  draw();

  ownBox.append(
    h("div", { class: "hr" }),
    field("Provider", prov), provNote,
    h("div", { class: "spacer" }),
    field("API key", key),
    field("Model", model, "Leave empty for the provider default where one exists."),
    baseField,
  );

  const body = h("div", {},
    modeCards, ownBox,
    h("div", { class: "hr" }),
    h("h4", {}, "Embeddings"),
    h("p", { class: "help" }, "Local vectors work everywhere. An embedding key upgrades dense retrieval; Jina enables true late chunking (whole-document context in every chunk vector)."),
    field("Embedding provider", embProv), embKey,
    h("div", { class: "note info", style: { marginTop: "14px" } }, icon("shield"),
      h("div", {}, "Keys are kept in sessionStorage for this tab only and sent in request headers. They are never written to the server's database, traces or logs.")),
  );

  modal({
    title: "Model & keys", body,
    actions: [
      { label: "Cancel", onClick: (close) => close() },
      { label: "Save", kind: "primary", onClick: (close) => {
        const next = { mode, provider: prov.value, apiKey: key.value.trim(), model: model.value.trim(), baseUrl: base.value.trim(),
          embedProvider: embProv.value, embedKey: embKey.value.trim() };
        if (mode === "own" && !next.apiKey && next.provider !== "custom") return toast("Enter an API key, or pick simulation mode.", "bad");
        if (mode === "own" && next.provider !== "anthropic" && !next.model) return toast("Name the model to use with this provider.", "bad");
        if (mode === "own" && next.provider === "custom" && !next.baseUrl) return toast("Enter the endpoint's base URL.", "bad");
        settings.set(next);
        toast("Model settings saved for this tab.", "ok");
        close();
      } },
    ],
  });
}
