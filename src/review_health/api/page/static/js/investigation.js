// Part 3, the investigation: a stored report of the period, or a new run, with every number traced back to the fact
// and the tool call it came from. The report's prose comes from a model, so it only ever becomes text nodes.

import { call, errorOf, withPeriod } from "./api.js";
import { el, show } from "./dom.js";
import { periodWords, signalName, statusWord } from "./format.js";

const PLACEHOLDER = /\{\{(fact|center|score|n):([^{}\s]+)\}\}/g; // the pattern of agent/checker.py
const FINISHED = ["done", "failed", "interrupted"];
const POLL_MS = 1000;
/** The run record's fields, in order, with their names. A field that the reply does not hold is skipped. */
const RUN_FIELDS = [
  ["model_turns", "Model turns"], ["read_tool_calls", "Tool calls, counted against the cap"],
  ["submissions", "Reports submitted"], ["repairs", "Repairs"], ["steps", "Steps"], ["wall_seconds", "Seconds"],
  ["cost_usd", "Dollars"], ["input_tokens", "Input tokens, not cached"],
  ["output_tokens", "Output tokens"], ["cache_read_tokens", "Cache reads"], ["cache_write_tokens", "Cache writes"],
  ["reason", "Why code wrote it"],
];
/** Names of the facts that are not one of the 13 signals: a group's share, one pull request's numbers, a caveat. */
const FACTS = {
  share_of_opened: "Share of pull requests opened", share_of_reviews: "Share of reviews",
  first_review_wait_hours: "Wait for a first review", time_to_merge_hours: "Time to merge",
  size_lines: "Lines changed", still_waiting_for_first_review: "Pull requests still waiting for a first review",
  still_open: "Pull requests still open",
};

const words = (code) => String(code).replaceAll("_", " ");

function factName(id, period) {
  const [signal, cut = "all:all", when] = id.split("/");
  const [split, group] = cut.split(":");
  const name = FACTS[signal] ?? signalName(signal);
  const of = split === "pr" ? `, pull request #${group}` : split === "all" ? ""
    : `, ${group.startsWith(split) ? "" : `${words(split)} `}${group}`; // reviewer_a, or size band xl
  return `${name}${of}${when && when !== period ? `, ${periodWords(when)}` : ""}`;
}

/** The text with each placeholder as a button that shows the number and lights its row in the evidence. */
function withNumbers(text, evidence, light) {
  const nodes = [];
  let end = 0;
  for (const match of text.matchAll(PLACEHOLDER)) {
    const [whole, kind, id] = match;
    const number = evidence.get(id)?.item.shown?.[kind];
    const press = (event) => light(id, event.currentTarget);
    nodes.push(text.slice(end, match.index), number === undefined ? whole : el("button", { type: "button",
      class: "number", title: "Show the fact behind this number", on: { click: press } }, number));
    end = match.index + whole.length;
  }
  nodes.push(text.slice(end));
  return nodes;
}

function evidenceTable(items, evidence, period) {
  const head = ["Fact", "Value", "Usual", "Score", "Status", "From"];
  return el("div", { class: "scroll" }, el("table", { class: "evidence" },
    el("thead", {}, el("tr", {}, head.map((name) => el("th", {}, name)))),
    el("tbody", {}, items.map((item) => {
      const cell = (label, ...content) => el("td", { "data-label": label }, content); // the label shows on a phone
      const row = el("tr", { tabindex: -1 },
        el("td", {}, factName(item.id, period), el("br"), el("code", {}, item.id)),
        cell("Value", item.shown?.fact ?? ""), cell("Usual", item.shown?.center ?? ""),
        cell("Score", item.shown?.score ?? ""), cell("Status", item.judgment ? statusWord(item.judgment.status) : ""),
        cell("From", item.tool === "first_message" ? "the first message" : `step ${item.step}, `,
          item.tool === "first_message" ? "" : el("code", {}, item.tool)));
      evidence.set(item.id, { item, row });
      return row;
    }))));
}

function stepsTable(steps) {
  const head = ["Step", "Kind", "Tool", "Input", "Facts returned", "Error"];
  return el("div", { class: "scroll" }, el("table", { class: "steps" },
    el("thead", {}, el("tr", {}, head.map((name) => el("th", {}, name)))),
    el("tbody", {}, steps.map((step) => el("tr", {}, el("td", {}, String(step.number)), el("td", {}, step.kind),
      el("td", {}, step.tool ? el("code", {}, step.tool) : ""),
      el("td", {}, step.input === null ? "" : el("code", {}, JSON.stringify(step.input))),
      el("td", {}, String(step.fact_ids.length)), el("td", {}, step.error ?? ""))))));
}

function runRecord(run) {
  const rows = RUN_FIELDS.filter(([field]) => run[field] !== undefined && run[field] !== null);
  return el("table", { class: "record" }, el("tbody", {}, rows.map(([field, name]) => el("tr", {},
    el("th", { scope: "row" }, name), el("td", {}, String(run[field]))))));
}

/** The confidence line. The page never formats the figure: when the report has a note that code wrote, the note
 * holds the figure, the count behind it and its limit. */
function confidence(saved) {
  const status = el("code", {}, String(saved.confidence_status ?? "none"));
  if (typeof saved.confidence_note === "string") {
    return el("p", {}, "Confidence: ", saved.confidence_note, " Status: ", status, ".");
  }
  if (saved.confidence === null || saved.confidence === undefined) {
    return el("p", {}, "Confidence: not calibrated, status ", status, ". The service gives no figure for this report.");
  }
  return el("p", {}, "Confidence: status ", status, ". The report has a figure, but no note to show it with.");
}

function report(body, period) {
  const saved = body.report;
  if (!saved) return [el("p", {}, `This run is ${body.status} and holds no report.`)];
  const evidence = new Map();
  let lit = null;
  let pressed = null;
  const light = (id, button) => {
    lit?.classList.remove("lit");
    pressed?.classList.remove("active");
    lit = evidence.get(id).row;
    pressed = button;
    lit.classList.add("lit");
    pressed.classList.add("active");
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    lit.scrollIntoView({ block: "center", behavior: still ? "auto" : "smooth" });
    lit.focus({ preventScroll: true });
  };
  const table = evidenceTable(saved.evidence, evidence, period); // first, so the text can find each row
  const text = (value) => withNumbers(value, evidence, light);
  const written = saved.report;
  const author = saved.run.kind === "model"
    ? `A model wrote this report: ${body.model}, prompt version ${body.prompt_version}. Code checked each number, `
      + "verdict and fact ID before it was saved, and wrote each number in."
    : "Code wrote this report from a template, because no model report could be used. The summary says why.";
  return [
    el("p", { class: "author" }, author),
    el("h3", {}, "Summary"), el("p", {}, text(written.summary)),
    el("h3", {}, "Likely cause"),
    el("p", { class: "cause" }, written.likely_cause === "none" ? "None named." : words(written.likely_cause)),
    confidence(saved),
    el("h3", {}, "What it means"), el("p", {}, text(written.meaning)),
    written.actions.length ? [el("h3", {}, "Actions"), el("ul", {}, written.actions.map((a) => el("li", {}, text(a))))]
      : null,
    el("h3", {}, "Checks"),
    written.checks.length ? el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {},
      el("th", {}, "Cause"), el("th", {}, "Verdict"), el("th", {}, "Reason"))), el("tbody", {}, written.checks.map(
      (check) => el("tr", {}, el("td", {}, words(check.cause)), el("td", {}, words(check.verdict)),
        el("td", {}, text(check.reason)))))))
      : el("p", {}, "No cause was checked."),
    el("h3", {}, "Evidence"),
    el("p", { class: "quiet" }, "Each fact that the report cites, and the step and tool that returned it. A number "
      + "in the text above lights its row."),
    table,
    el("h3", {}, "The run"), runRecord(saved.run),
    body.steps.length ? el("details", { class: "table-view" }, el("summary", {}, "Show the steps"),
      stepsTable(body.steps)) : null,
  ];
}

/** Show the stored investigations of the finding's period, and start a new one with the button. `current` is
 * false once another period is opened: then this part stops polling and drops late replies. */
export async function showInvestigation(body, path, finding, current) {
  const [from, to] = finding.period.split("..");
  const listPath = withPeriod(`${path}/review-health/investigations`, { from, to });
  const button = el("button", { type: "button" }, "Investigate this period");
  const picker = el("span", { class: "picker" });
  const status = el("p", { class: "quiet", role: "status" });
  const result = el("div");
  show(body, el("div", { class: "investigate" }, button, picker), status, result);

  let asked = 0; // the latest run asked for: a reply or a poll for an older one is dropped
  const fresh = (ticket) => current() && ticket === asked;

  /** Poll a run that is not finished, about once a second, and show its steps until it ends. */
  const follow = async (id) => {
    const ticket = ++asked;
    button.disabled = true;
    for (;;) {
      const reply = await call(`/v1/investigations/${encodeURIComponent(id)}`);
      if (!fresh(ticket)) return;
      const run = reply.body;
      if (reply.status !== 200 || FINISHED.includes(run.status)) {
        show(status, reply.status === 200 ? `The run is ${run.status}.` : errorOf(reply).message);
        if (reply.status === 200) show(result, report(run, finding.period));
        button.disabled = false;
        if (reply.status === 200) await list(id);
        return;
      }
      show(status, `The run is ${run.status}: ${run.steps.length} steps so far.`);
      show(result, run.steps.length ? stepsTable(run.steps) : null);
      await new Promise((resolve) => { setTimeout(resolve, POLL_MS); });
    }
  };

  /** Show a run: its report when it has ended, or its steps as they come while it runs. */
  const open = async (id) => {
    const ticket = ++asked;
    const reply = await call(`/v1/investigations/${encodeURIComponent(id)}`);
    if (!fresh(ticket)) return;
    if (reply.status === 200 && !FINISHED.includes(reply.body.status)) {
      await follow(id);
      return;
    }
    show(result, reply.status === 200 ? report(reply.body, finding.period) : errorOf(reply).message);
    button.disabled = false;
  };

  const list = async (chosen) => {
    const reply = await call(listPath);
    if (!current()) return;
    if (reply.status !== 200) {
      show(status, errorOf(reply).message);
      return;
    }
    const runs = reply.body;
    if (runs.length === 0) {
      show(picker);
      show(status, "No investigation of this period is stored yet. The button starts one.");
      return;
    }
    // The newest report that a model wrote; a template only when the period has none, so a template that the
    // button saved never hides a model's report on a reload.
    const newest = runs.find((run) => run.report_kind === "model") ?? runs.find((run) => run.status === "done");
    const first = chosen ?? (newest ?? runs[0]).id;
    const select = el("select", { id: "run", on: { change: () => open(select.value) } }, runs.map((run) => el("option",
      { value: run.id, selected: run.id === first }, `${run.model}, prompt ${run.prompt_version}, `
        + `${run.started_at}, ${run.status}`)));
    show(picker, el("label", { for: "run" }, `Stored runs: ${runs.length}`), select);
    if (!chosen) {
      show(status);
      await open(first);
    }
  };

  button.addEventListener("click", async () => {
    button.disabled = true;
    show(status, "Starting the investigation.");
    const reply = await call(listPath, "POST");
    if (!current()) return;
    if (reply.status === 202 || (reply.status === 200 && !FINISHED.includes(reply.body.status))) {
      await follow(reply.body.id); // a new run, or the same one that runs already
      return;
    }
    if (reply.status === 200) {
      show(status, "This investigation is stored already: the same period, sync, model and prompt version.");
      show(result, report(reply.body, finding.period));
      await list(reply.body.id);
    } else {
      show(status, errorOf(reply).message);
    }
    button.disabled = false;
  });

  await list(null);
}
