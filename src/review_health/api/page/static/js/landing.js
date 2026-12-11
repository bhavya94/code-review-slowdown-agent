// The landing page: the repository field, the example and period chips, the custom period, and the set-up lines.

import { call, repoPath, withPeriod } from "./api.js";
import { $, $$, el } from "./dom.js";
import { S } from "./state.js";
import { addDays, day, today } from "./words.js";

const LAST_TWO_WEEKS = "Last 2 weeks";
let latest = 0; // the number of the latest period load: an older one's reply is dropped

function chips(host, items, render, pick, on = 0) {
  items.forEach((item, i) => host.append(el("button", { type: "button", class: "chip" + (i === on ? " on" : ""), onclick: (event) => {
    $$(".chip", host).forEach((c) => c.classList.toggle("on", c === event.currentTarget)); pick(item);
  } }, render(item))));
}

function customWords() {
  const start = addDays(S.custom.end, -S.custom.days);
  $("#words").textContent = `${S.custom.days} days, ${day(start)} to ${day(S.custom.end)}`;
}

/** The custom period, as the API takes it: `to` is the day after the period ends. */
export const customPeriod = () => ({ from: addDays(S.custom.end, -S.custom.days), to: S.custom.end });

function setup() {
  const host = $("#setup"); host.replaceChildren();
  const line = (name, set, variable, off, on) => el("details", {},
    el("summary", {}, name, el("span", { class: "state" + (set ? " set" : ""), text: set ? "set" : "not set" })),
    el("p", { text: set ? on : off }),
    set ? null : el("pre", { text: `# in the file .env, beside the Makefile\n${variable}=your-key-here\n\n# then start again\nmake serve` }));
  host.append(
    line("GitHub token", S.setup.github_token, "GITHUB_TOKEN", "You can analyze the six repositories above now. Add a token to read any public repository.", "Any public repository can be read."),
    line("Model key", S.setup.model_key, "ANTHROPIC_API_KEY", "You will see a stored real run of the agent, replayed. Add a key to run the agent live.", "The agent runs live."));
}

/** The period to open: with no model key, the first suggested period that has a stored report from a model, so the
 * page replays a real run; otherwise the first suggested period; otherwise the last 2 weeks. */
export async function defaultPeriod(path, periods) {
  const suggested = periods.filter((p) => p.suggested);
  if (!S.setup.model_key) {
    for (const period of suggested) {
      const runs = await call(withPeriod(`${path}/review-health/investigations`, period));
      if (runs.status === 200 && runs.body.some((run) => run.report_kind === "model" && run.status === "done")) return period;
    }
  }
  return suggested[0] ?? periods.find((p) => p.label === LAST_TWO_WEEKS) ?? null;
}

/** The period chips of `repo`, from its suggestions, once the store holds it. */
export async function periods(repo) {
  const mine = ++latest;
  const host = $("#periods"), path = repoPath(repo);
  const custom = { label: "Custom…", custom: true };
  const pick = (p) => { $("#custom").hidden = !p.custom; S.useCustom = Boolean(p.custom); if (!p.custom) S.period = p; };
  const reply = path && S.setup.stored.includes(repo) ? await call(`${path}/suggestions`) : null;
  if (mine !== latest) return;
  host.replaceChildren(el("span", { class: "label", text: "Period" }));
  $("#custom").hidden = true; S.useCustom = false; S.period = null; S.periodRepo = repo;
  if (!reply || reply.status !== 200) {
    S.custom.end = today(); customWords();
    chips(host, [custom], (p) => p.label, pick, -1);
    host.append(el("span", { class: "label", text: "suggested once the repository loads" }));
    return;
  }
  const list = reply.body.periods, chosen = await defaultPeriod(path, list);
  if (mine !== latest) return;
  S.period = chosen; S.custom.end = (chosen ?? list[0])?.to ?? today(); customWords();
  chips(host, [...list, custom],
    (p) => p.suggested ? [el("span", { class: "dot" }), p.label, el("span", { class: "why", text: " · suggested: " + p.why })] : p.label,
    pick, list.indexOf(chosen));
}

/** Builds the landing page. `analyze({repo, from, to})` opens the result; with no `from`, the default period. */
export function landing(analyze) {
  const known = (name) => S.setup.bundled.includes(name) || S.setup.stored.includes(name);
  const order = (name) => (S.setup.stored.includes(name) ? 0 : 2) + (name === "astral-sh/uv" ? 0 : 1);
  const examples = [...S.setup.bundled].sort((a, b) => order(a) - order(b)); // a stable sort keeps the reply's order
  const choose = (name) => { $("#repo").value = name; $("#note").hidden = true; periods(name); };
  chips($("#repos"), examples, (name) => name, choose);
  $("#repo").value = examples[0] ?? "";
  $("#repo").addEventListener("change", () => periods($("#repo").value.trim()));
  [7, 14, 21, 28].forEach((days) => $("#lengths").append(el("button", { type: "button", class: "chip" + (days === 14 ? " on" : ""), text: days + " days", onclick: (event) => {
    $$("#lengths .chip").forEach((c) => c.classList.toggle("on", c === event.currentTarget)); S.custom.days = days; customWords(); } })));
  $("#earlier").addEventListener("click", () => { S.custom.end = addDays(S.custom.end, -7); customWords(); });
  $("#later").addEventListener("click", () => { S.custom.end = addDays(S.custom.end, 7); customWords(); });
  setup();
  periods($("#repo").value);
  $("#ask").addEventListener("submit", (event) => {
    event.preventDefault();
    const name = $("#repo").value.trim().replace(/^https?:\/\/github\.com\//, "").replace(/\/$/, "");
    const note = $("#note");
    if (!/^[\w.-]+\/[\w.-]+$/.test(name) || !repoPath(name)) { note.textContent = "Write the repository as owner/name, such as astral-sh/uv."; note.hidden = false; $("#repo").focus(); return; }
    if (!known(name) && !S.setup.github_token) {
      note.textContent = `${name} is not in the bundled data. Add a GitHub token to read it: see "GitHub token" below. Or pick one of the six above.`;
      note.hidden = false; $("#repo").focus(); return;
    }
    note.hidden = true;
    const period = S.useCustom ? customPeriod() : S.periodRepo === name ? S.period : null;
    analyze({ repo: name, from: period?.from, to: period?.to });
  });
}
