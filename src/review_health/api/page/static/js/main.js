// The page: the landing, then the result. The address holds the state (?repo=…&from=…&to=…&tab=…), so a link opens
// a result.

import { call } from "./api.js";
import { run, shown, stop, tabsWith } from "./board.js";
import { $, $$, el } from "./dom.js";
import { landing } from "./landing.js";
import { S } from "./state.js";

const TABS = ["insights", "trace", "evals"];
let current = null; // the result's {repo, from, to}

function address(tab) {
  const query = current ? new URLSearchParams({ repo: current.repo, ...(current.from ? { from: current.from, to: current.to } : {}), ...(tab !== "insights" ? { tab } : {}) }) : null;
  return query ? `/?${query}` : "/";
}

/** The trace and the evals tabs come next; until then each says so. */
function later(host) {
  host.append(el("div", { class: "pending mt16" }, el("b", { text: "pending" }), "This tab is not wired to the service yet."));
}

function tab(name, write = true) {
  if (!TABS.includes(name)) name = "insights";
  $$(".tab").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.tab === name)));
  TABS.forEach((id) => { $("#" + id).hidden = id !== name; });
  $("#status").hidden = name !== "insights";
  if (name !== "insights" && shown() && !$("#" + name).children.length) later($("#" + name));
  if (write && current) history.replaceState(null, "", address(name));
}

function analyze(choice, write = true) {
  current = { repo: choice.repo, from: choice.from, to: choice.to };
  $("#landing").hidden = true; $("#board").hidden = false; window.scrollTo(0, 0);
  if (write) history.pushState(null, "", address("insights"));
  tab(choice.tab ?? "insights", false);
  run(choice, (period) => { current.from = period.from; current.to = period.to; history.replaceState(null, "", address(choice.tab ?? "insights")); });
}

function home() {
  stop(); S.run++; current = null;
  $("#board").hidden = true; $("#landing").hidden = false; $("#trace").replaceChildren(); $("#evals").replaceChildren(); window.scrollTo(0, 0);
}

function route() {
  const params = new URLSearchParams(location.search), repo = params.get("repo");
  if (!repo) return home();
  analyze({ repo, from: params.get("from") ?? undefined, to: params.get("to") ?? undefined, tab: params.get("tab") ?? undefined }, false);
}

const reply = await call("/v1/setup");
if (reply.status === 200) S.setup = reply.body;
tabsWith(tab);
landing(analyze);
$$(".tab").forEach((t) => t.addEventListener("click", () => tab(t.dataset.tab)));
$("#again").addEventListener("click", () => { home(); history.pushState(null, "", "/"); });
window.addEventListener("popstate", route);
route();
