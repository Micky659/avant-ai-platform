// Which model answers, and with whose key. Keys stay in this tab.
import { PROVIDERS, api, button, config, dialog, field, h, input, modelName, mount, note, select, settings, toast } from "./core.js";

export function modelLabel(cf) {
  const s = settings.get();
  if (s.mode === "demo") return `${modelName(cf?.demo.model) || "Trial"}, free trial`;
  if (s.mode === "own") return `${s.model || PROVIDERS[s.provider]}, your key`;
  return "No model";
}

export async function openSettings() {
  const cf = await config(true), s = settings.get(), v = { ...s };
  const ownBox = h("div", { class: "stack own" });
  const choices = h("div", { class: "choices", role: "radiogroup", "aria-label": "Model" });
  const row = (id, title, text, off) => h("label", { class: "choice" }, h("input", { type: "radio", name: "mode", checked: v.mode === id, disabled: off, onchange: () => { v.mode = id; ownBox.hidden = id !== "own"; } }),
    h("span", {}, h("b", {}, title), h("span", { class: "help" }, text)));
  mount(choices,
    row("simulation", "No model", "The sample, the decision tools and the seal work without one. When you build a report, a stand-in copies sentences from your sources. Its output is labelled as simulated."),
    row("demo", "Free trial", cf.demo.enabled
      ? `${cf.demo.model || cf.demo.provider}, paid for by this server. Today you have ${cf.demo.checks_left} checks, ${cf.demo.plans_left} plans and ${cf.demo.runs_left} report ${cf.demo.runs_left === 1 ? "run" : "runs"} left.`
      : "This server offers no trial.", !cf.demo.enabled),
    row("own", "My own key", "Your text goes to the provider you choose, under its terms."));
  const model = input({ value: v.model, spellcheck: "false", oninput: (e) => { v.model = e.target.value.trim(); } });
  const base = field("Address of the endpoint", input({ value: v.baseUrl, placeholder: "https://…/v1", oninput: (e) => { v.baseUrl = e.target.value.trim(); } }), "It has to speak the OpenAI chat format.");
  const modelHelp = h("p", { class: "help" });
  const sync = () => {
    base.hidden = v.provider !== "custom";
    modelHelp.textContent = v.provider === "anthropic" ? "Leave empty for claude-opus-5-5." : "The exact id of the model.";
  };
  mount(ownBox, h("div", { class: "two" }, field("Provider", select(Object.entries(PROVIDERS), v.provider, (x) => { v.provider = x; sync(); })),
    h("div", {}, field("Model", model), modelHelp)),
  field("API key", input({ type: "password", value: v.apiKey, autocomplete: "off", spellcheck: "false", oninput: (e) => { v.apiKey = e.target.value.trim(); } }),
    "Kept in this browser tab and sent with your requests. The server never writes it down."), base,
  h("details", {}, h("summary", {}, "Embeddings for building"), h("div", { class: "stack" },
    field("Method", select([["none", "Local vectors, no key"], ["openai", "OpenAI text-embedding-3-small"], ["jina", "Jina v3, late chunking"]], v.embedProvider, (x) => { v.embedProvider = x; })),
    field("Key for embeddings", input({ type: "password", value: v.embedKey, autocomplete: "off", oninput: (e) => { v.embedKey = e.target.value.trim(); } })))));
  sync();
  ownBox.hidden = v.mode !== "own";
  const d = dialog("Settings", h("div", { class: "stack" }, h("fieldset", {}, h("legend", { class: "label" }, "Language model"), choices), ownBox, cf.accounts === "off" ? null : accountBox(cf),
    cf.keep_hours ? note("plain", `Work is deleted after ${cf.keep_hours >= 48 ? `${Math.round(cf.keep_hours / 24)} days` : `${cf.keep_hours} hours`} without use, unless it is on legal hold.`) : note("plain", "Work stays on this server until you delete it.")),
  [button("Cancel", { onClick: () => { d.close(); } }), button("Save", { kind: "primary", onClick: () => {
    if (v.mode === "own" && !v.apiKey && v.provider !== "custom") return toast("Enter the API key, or choose another option.", true);
    if (v.mode === "own" && v.provider !== "anthropic" && !v.model) return toast("Enter the id of the model.", true);
    if (v.mode === "own" && v.provider === "custom" && !v.baseUrl) return toast("Enter the address of the endpoint.", true);
    settings.set(v);
    d.close();
    toast("Settings saved for this tab.");
  } })]);
}

function accountBox(cf) {
  const box = h("fieldset", { class: "stack" });
  const out = async () => { await api.post("/account/logout"); location.reload(); };
  api.get("/account").then(({ account }) => {
    if (account) return mount(box, h("legend", { class: "label" }, "Account"), h("p", {}, `Signed in as ${account.name} (${account.email}).`), button("Sign out", { kind: "small", onClick: out }));
    mount(box, h("legend", { class: "label" }, "Account"), signIn(cf));
  });
  return box;
}

export function signIn() {
  const f = { email: "", password: "", name: "" };
  let fresh = false;
  const name = field("Name", input({ autocomplete: "name", oninput: (e) => { f.name = e.target.value; } }), "It is printed on what you release.");
  const go = button("Sign in", { kind: "primary", onClick: async () => { await api.post(fresh ? "/account/register" : "/account/login", f); location.reload(); } });
  const swap = button("Create an account", { kind: "quiet", onClick: () => { fresh = !fresh; name.hidden = !fresh; go.textContent = fresh ? "Create account" : "Sign in"; swap.textContent = fresh ? "I have an account" : "Create an account"; } });
  name.hidden = true;
  return h("div", { class: "stack" }, name, h("div", { class: "two" }, field("Email", input({ type: "email", autocomplete: "email", oninput: (e) => { f.email = e.target.value; } })),
    field("Password", input({ type: "password", autocomplete: "current-password", oninput: (e) => { f.password = e.target.value; } }), "At least 10 characters.")), h("div", { class: "row" }, go, swap));
}
