// The Agent trace tab: the run's figures, then each turn from the stored transcript and steps: what the model asked
// for, what each tool sent back, the report with its blanks, the checker's result, and what was saved.

import { el } from "./dom.js";

const FIRST = 3; // the lines of a tool's reply shown before the toggle
const RUBRIC = ["Every blank names a fact that a tool returned in this run.", "No number is typed into the text.", "Each verdict fits what its facts show."];

/** A tool's reply as lines, each one fact exactly as the model saw it; any other reply is one line. */
function lines(content) {
  if (typeof content !== "string") return [];
  return /^\[\{.*\}\]$/s.test(content) ? content.slice(1, -1).split(/(?<=\}),(?=\{)/) : [content];
}

/** The report's text with each blank marked: a blank names a fact, never its number. */
function blanks(text) {
  const raw = el("div", { class: "raw" }); let end = 0;
  for (const match of text.matchAll(/\{\{[^}]+\}\}/g)) { raw.append(text.slice(end, match.index), el("mark", { text: match[0] })); end = match.index + match[0].length; }
  raw.append(text.slice(end)); return raw;
}

function reply(said) {
  const all = lines(said?.content);
  if (!all.length) return null;
  return el("div", { class: "raw mb10" }, all.slice(0, FIRST).join("\n"),
    all.length > FIRST ? el("details", {}, el("summary", { class: "more", text: "Show the rest" }), "\n" + all.slice(FIRST).join("\n")) : null);
}

/** Builds the tab into `host` from the shown result `D`: {finding, run}. */
export function trace(host, D) {
  const { finding: F, run: I } = D, run = I.report.run, shown = run.shown;
  const said = new Map(I.transcript.map((entry) => [entry.number, entry]));
  const kpi = (name, value) => el("div", { class: "kpi" }, el("span", { class: "label", text: name }), el("b", { text: value }));
  const turn = (who, sub, ...body) => el("div", { class: "turn" }, el("div", { class: "who" }, el("b", { text: who }), sub), el("div", {}, body));
  const start = I.steps.length ? `The first message gives the model the finding as facts, each with an ID: 13 signals, ${F.shown.unusual} of them unusual.`
    : `Code read the finding: 13 signals, ${F.shown.unusual} of them unusual.`;
  const turns = [turn("Start", "code", el("p", { text: start }))];
  let n = 0, wrote = false;
  for (const step of I.steps) {
    if (step.kind !== "model") continue;
    const entry = said.get(step.number), calls = entry?.calls ?? [], reads = calls.filter((c) => c.tool !== "submit_report");
    const submit = calls.find((c) => c.tool === "submit_report");
    const results = I.steps.filter((s) => s.kind === "tool" && s.number > step.number && s.number <= step.number + calls.length);
    const body = [];
    if (entry?.text) { wrote = true; body.push(el("div", { class: "raw mb10", text: entry.text })); }
    if (reads.length) {
      body.push(el("p", { class: "mb10", text: reads.length > 1 ? "The model asked for these tools at once." : "The model asked for this tool." }));
      for (const call of reads) {
        const result = results.find((s) => s.tool === call.tool && JSON.stringify(s.input) === JSON.stringify(call.input));
        body.push(el("div", { class: "call" }, el("b", { text: call.tool }), el("span", { text: JSON.stringify(call.input) }), result ? el("span", { class: "ret", text: `→ ${result.shown.facts} facts` }) : null),
          result ? reply(said.get(result.number)) : null);
      }
    }
    if (submit) {
      body.push(el("p", { class: "mb10", text: "The model wrote the report. A blank stands wherever a number goes; it names the fact, never the number." }),
        blanks(submit.input.summary ?? ""));
    }
    if (!entry) body.push(el("p", { text: "The store holds no transcript of this turn: only its time and its tokens." }));
    turns.push(turn(`Turn ${++n}`, `model · ${step.shown.seconds}`, body));
    const checked = submit && results.find((s) => s.tool === "submit_report");
    if (checked) {
      const errors = said.get(checked.number)?.checker_errors ?? [];
      turns.push(errors.length
        ? turn("Check", "code", el("span", { class: "pill", text: "✗ Code checked the report: it failed, so the model gets one repair turn" }), el("ul", { class: "rub mt12" }, errors.map((t) => el("li", { text: t }))))
        : turn("Check", "code", el("span", { class: "verdict", text: "✓ Code checked the report: passed" }), el("ul", { class: "rub mt12" }, RUBRIC.map((t) => el("li", { text: t })))));
    }
  }
  if (run.kind === "template") {
    turns.push(turn("Template", "code", el("p", { text: run.reason === "no_model_key" ? "No model key is set, so no model ran. Code wrote the report from the finding alone." : "The agent did not finish, so code wrote the report from the finding alone." })));
  }
  turns.push(turn("Saved", "code", el("p", { text: run.kind === "template" ? "Code saved the report." : `Code wrote each number into its blank and saved the report. ${shown.input_tokens} input tokens, ${shown.output_tokens} output tokens.` })));
  host.append(...[
    el("div", { class: "kpis" }, kpi("Model turns", shown.model_turns), kpi("Tool reads", shown.read_tool_calls), kpi("Reports sent", shown.submissions), kpi("Time", shown.seconds), kpi("Cost", shown.cost)),
    el("div", { class: "panel" }, turns),
    n > 0 && !wrote ? el("p", { class: "status", text: "The model wrote no visible text in this run: each turn holds only its tool calls." }) : null].filter(Boolean));
}
