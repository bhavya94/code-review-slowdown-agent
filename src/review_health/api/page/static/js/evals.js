// The Evals tab: the detector's dots, the bake-off, the three-model table, the judge and the stored runs, from
// GET /v1/evals. The tiles go in the order of the system: statistics first, then the agent, then the judge.
// Every figure is the reply's own text. The rubric's short names, the kinds of break and the three arms of the
// three-way test are fixed text; a part with no data yet says "pending".

import { el } from "./dom.js";

const RUBRIC = [["grounded", "every claim rests on a cited fact"], ["reasoned", "the cause is argued from the evidence"], ["calibrated", "no more certainty than the evidence gives"],
  ["actionable", "each action follows from the finding"], ["clear", "the first two sentences say what changed"]];
const BREAKS = { unsupported_claim: "A claim with no fact behind it", wrong_cause: "A wrong cause swapped in", certain_wording: "Hedges turned into certainty",
  generic_actions: "Generic advice as the actions", first_sentences_moved: "The first two sentences moved to the end" };
const ARMS = { loop: "The agent with tools", all_facts: "One call, every fact", finding_only: "One call, the finding alone" };
const WRITERS = { "claude-opus-5-5": "Opus", "claude-sonnet-5-5": "Sonnet", "claude-haiku-5-5": "Haiku" };
const name = (line) => line[0].toUpperCase() + line.slice(1);
const pendingBox = (text) => el("div", { class: "pending" }, el("b", { text: "pending" }), text);
const table = (heads, rows) => el("table", {}, el("tr", {}, heads.map((h) => el("th", { text: h }))), rows.map((row) => el("tr", {}, row.map((v) => el("td", { text: v })))));

/** A person against the judge, line by line: the passes of each, the reports with the same grade, and kappa. When
 * an earlier version of the judge's prompt was scored on the same labels, its passes and its kappa sit beside. */
function agreed(H, reading, before) {
  const rows = Object.entries(H), was = before ? before.lines : null, v = before ? `v${Number(before.prompt_version) + 1}` : "";
  const few = rows.find(([, row]) => row.note);
  const heads = was ? ["Line", "I pass", `Judge, v${before.prompt_version}`, `Judge, ${v}`, `Kappa, v${before.prompt_version}`, `Kappa, ${v}`]
    : ["Line", "I pass", "Judge passes", "Same grade", "Kappa"];
  const cells = ([line, row]) => was
    ? [name(line), row.person, was[line].judge, row.judge, was[line].kappa.split(" ")[0], row.kappa + (row.note ? " *" : "")]
    : [name(line), row.person, row.judge, row.same, row.kappa + (row.note ? " *" : "")];
  return [table(heads, rows.map(cells)),
    el("p", { class: "jfine", text: "I graded 30 reports blind, with the same rubric. Kappa is the agreement beyond what chance gives: 1 is full agreement and 0 is chance, with a 90% interval in brackets." + (few ? ` * ${few[1].note}.` : "") }),
    was ? el("p", { class: "jfine", text: `I wrote ${v} of the judge's prompt after reading where v${before.prompt_version} and I differed. So ${v} is tuned on these labels, and its kappa is not a clean test.` }) : null,
    reading ? el("p", { class: "reading", text: reading }) : null];
}

/** The judge's tile: its rubric, the three tests of the judge itself, and what it found in the real reports. */
function judge(J) {
  const head = [el("span", { class: "label", text: J.model ? `The judge · ${J.model}, on a rubric of five lines` : "The judge" }), el("h3", { text: "Is the explanation any good?" })];
  if (J.status === "pending") {
    return el("div", { class: "tile e12" }, head, pendingBox("A second model grades each report on a rubric. I test the judge first, on reports broken on purpose and on a person's labels. Its scores go here."));
  }
  const writers = Object.keys(J.pass);
  const again = J.self_agreement.status === "pending" ? pendingBox("The same reports, graded twice.")
    : table(["Line", "Same grade twice"], Object.entries(J.self_agreement).map(([line, same]) => [name(line), same]));
  const person = J.human.status === "pending" ? pendingBox("A person grades 30 blind reports with the same rubric. Cohen's kappa for each line goes here.") : agreed(J.human, J.human_reading, J.human_before);
  return el("div", { class: "tile e12" }, head,
    el("p", { class: "jlede", text: "A cause label is not enough, the wording is what a reader acts on. So a second model (the \"judge\") grades every report on five lines, each pass or fail. A judge is one more model that can be wrong, hence I test it before I trust it." }),
    el("div", { class: "rubrow" }, RUBRIC.map(([line, means]) => el("div", {}, el("b", { text: name(line) }), means))),
    el("div", { class: "jgrid" },
      el("div", {}, el("h4", { text: "1 · Does it catch a report I broke?" }),
        table(["The break I made", "Line", "Caught", "Before the break"], Object.entries(J.catch).map(([kind, row]) => [BREAKS[kind] || kind, name(row.line), row.caught, row.failed_unbroken])),
        el("p", { class: "jfine", text: "\"Before the break\" is how many of the same reports failed that line while they were still good. Where that is high, a catch proves little." })),
      el("div", {}, el("h4", { text: "What it says about the real reports" }),
        table(["Passes", ...writers.map((w) => WRITERS[w] || w)], RUBRIC.map(([line]) => [name(line), ...writers.map((w) => J.pass[w][line])])),
        el("p", { class: "jfine", text: "The first reports of every stored run, by the model that wrote them." })),
      el("div", { class: "narrow" }, el("h4", { text: "2 · Does it agree with itself?" }), again),
      el("div", { class: "wide" }, el("h4", { text: "3 · Does it agree with a person?" }), person)));
}

/** The bake-off's tile: the product's method against five classic ones, each with the threshold its rule chose. */
function bakeoff(B) {
  const head = [el("span", { class: "label", text: "The bake-off · six ways to find the outlier, no model" }), el("h3", { text: "Would a simpler method find more?" }),
    el("p", { class: "jlede", text: "One could find the outlier with a simpler classic method too. So I scored five of them against the robust score that this tool uses, on the same planted slowdowns." })];
  if (!B || B.status === "pending") return el("div", { class: "tile e7" }, head, pendingBox("One rule picks every method's threshold on the tuning repositories. The results go here."));
  const sizes = Object.keys(B.methods[0].recall).slice(-2);
  return el("div", { class: "tile e7" }, head,
    el("div", { class: "dense" }, table(["Method", "Threshold", ...sizes.map((s) => `Found at ${s}`), "False flags"],
      B.methods.map((m) => [m.chosen_by === "the product" ? `${name(m.label)}, as the product has it` : name(m.label), m.threshold, ...sizes.map((s) => m.recall[s]), m.false_flags]))),
    el("p", { class: "jfine", text: "Every row but the first has its threshold from one rule, set on the tuning repositories only." }),
    el("p", { class: "reading", text: B.reading }));
}

/** The three-way test's tile: the loop against two one-call arms, one small table for each model. */
function threeWay(A) {
  const head = [el("span", { class: "label", text: "The three-way test · the same held-out cases, three ways" }), el("h3", { text: "Does the agent loop earn its keep?" })];
  if (!A || A.status === "pending") {
    return el("div", { class: "tile e5" }, head, el("ol", { class: "rub" }, Object.values(ARMS).map((a) => el("li", { text: a }))),
      pendingBox("The same cases, three ways, graded by the planted cause and by the judge."));
  }
  const models = [...new Set(A.arms.map((a) => a.model))];
  return el("div", { class: "tile e5" }, head,
    models.map((model) => el("div", { class: "dense" }, el("span", { class: "label", text: model }),
      table(["Arm", "Right cause", "Holds back", "Cost"], A.arms.filter((a) => a.model === model).map((a) => [ARMS[a.arm] || a.arm, a.cause, a.restraint, a.cost])))),
    el("p", { class: "reading", text: A.reading }));
}

/** Builds the tab into `host` from the evals reply `E`, or says why there is none. */
export function evals(host, E, problem) {
  if (!E) return host.append(el("div", { class: "pending mt16" }, el("b", { text: "pending" }), problem));
  const dots = (hit, all, cls) => el("div", { class: "dots" }, Array.from({ length: all }, (_, i) => el("i", { class: i < hit ? cls : "" })));
  // The dots are a picture of the reply's own "18 of 38": the page counts them out, and writes the reply's text.
  const [hit, all] = E.detector.flagged.split(" of ").map(Number), [bad, quiet] = E.detector.false_flags.split(" of ").map(Number);
  host.append(el("div", { class: "egrid" },
    el("div", { class: "tile e5" }, el("span", { class: "label", text: "Layer 1 · statistics, no model" }), el("h3", { text: "Does it find the slowdown?" }),
      dots(hit, all, "y"), el("p", { text: `${E.detector.flagged} planted slowdowns of 3 times were flagged.` }),
      dots(bad, quiet, "bad"), el("p", { text: `${E.detector.false_flags} quiet periods were flagged by mistake.` })),
    bakeoff(E.bakeoff),
    el("div", { class: "tile e7 bg-eval" }, el("span", { class: "label", text: "Layer 3 · the agent, on repositories it never saw" }), el("h3", { text: "Does it name the right cause?" }),
      table(["Model", "Right cause", "Holds back", "First try", "Cost", "Time"], E.agent.map((a) => [a.model, a.cause, a.restraint, a.first_try, a.cost, a.seconds]))),
    threeWay(E.ablation),
    judge(E.judge),
    el("div", { class: "tile e12 bg-hot" }, el("span", { class: "label", text: `From ${E.runs.count} stored runs · ${E.runs.cost} in all` }), el("h3", { text: "What is weak, said plainly" }),
      el("ul", { class: "weak" }, E.weak.map((w) => el("li", { text: w }))))));
}
