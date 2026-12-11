// The form: a repository and a period, also read from the URL query, so a link opens a period.

import { call, errorOf, repoPath, withPeriod } from "./api.js";
import { el, show } from "./dom.js";
import { showInvestigation } from "./investigation.js";
import { showPeriod } from "./period.js";
import { showPulls } from "./pulls.js";

const form = document.getElementById("period-form");
const message = document.getElementById("message");
const through = document.getElementById("through");
const parts = ["period", "pulls", "investigation"].map((id) => document.getElementById(id));
const intro = message.textContent.trim();
let latest = 0; // the number of the latest load: a slower, older reply is dropped
let latestPulls = 0;

function fromQuery() {
  const query = new URLSearchParams(window.location.search);
  return { repo: query.get("repo") ?? "", from: query.get("from") ?? "", to: query.get("to") ?? "" };
}

function fillForm(choice) {
  for (const name of ["repo", "from", "to"]) form.elements[name].value = choice[name];
}

/** What went wrong, as text: the service's message, and for a period outside the store, what would help. */
function problem(error, repo, to) {
  const lines = [el("p", {}, error.message)];
  if (error.code === "not_covered") {
    const { covered_from: start, synced_through: end } = error.details ?? {};
    const sync = el("code", {}, `uv run --env-file .env review-health sync ${repo}`);
    if (!start || !end) {
      lines.push(el("p", {}, "The store holds no finished sync of it. A sync is needed first: ", sync));
    } else if (`${to}T00:00:00Z` > end) {
      lines.push(el("p", {}, `The store covers ${start} to ${end}. A sync is needed first: `, sync));
    } else { // the end is covered, so the 8 baseline periods reach back before the first sync's history
      lines.push(el("p", {}, `The store covers ${start} to ${end}, and the 8 baseline periods of this one start `
        + "earlier. Choose a later or a shorter period."));
    }
  }
  return el("div", { class: "problem" }, lines);
}

/** Clear the parts, and drop any reply still on its way. Returns the number of the new load. */
function restart() {
  for (const part of parts) part.hidden = true;
  through.textContent = "";
  latest += 1;
  return latest;
}

async function load(choice) {
  const ticket = restart();
  const path = repoPath(choice.repo);
  if (path === null) {
    show(message, "Write the repository as owner/name, such as astral-sh/uv.");
    return;
  }
  show(message, "Reading the period.");
  const reply = await call(withPeriod(`${path}/review-health`, choice));
  if (ticket !== latest) return;
  if (reply.status !== 200) {
    show(message, problem(errorOf(reply), choice.repo.trim(), choice.to));
    return;
  }
  const finding = reply.body;
  through.textContent = `Data through ${finding.synced_through}`;
  show(message);
  parts[0].hidden = parts[1].hidden = false; // shown first, so the charts can measure their width
  const pulls = document.getElementById("pulls-body");
  const openPulls = async (period) => {
    const pullsTicket = ++latestPulls;
    pulls.classList.add("loading"); // the last chart stays until the new one comes
    const [from, to] = period.split("..");
    const rows = await call(withPeriod(`${path}/pull-requests`, { from, to }));
    if (pullsTicket !== latestPulls || ticket !== latest) return;
    pulls.classList.remove("loading");
    if (rows.status === 200) showPulls(pulls, finding.repo, period, rows.body);
    else show(pulls, problem(errorOf(rows), finding.repo, to));
  };
  showPeriod(document.getElementById("period-body"), finding, openPulls);
  openPulls(finding.period);
  parts[2].hidden = false;
  showInvestigation(document.getElementById("investigation-body"), path, finding, () => ticket === latest);
}

/** Open the period in the URL query, if it names one. */
function openQuery() {
  const choice = fromQuery();
  fillForm(choice);
  if (choice.repo && choice.from && choice.to) {
    load(choice);
  } else {
    restart();
    show(message, intro);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const choice = { repo: form.elements.repo.value.trim(), from: form.elements.from.value, to: form.elements.to.value };
  window.history.pushState(null, "", `?${new URLSearchParams(choice)}`);
  load(choice);
});

window.addEventListener("popstate", openQuery);
openQuery();
