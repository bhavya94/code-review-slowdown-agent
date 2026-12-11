// The Evals tab: the detector's dots, the three-model table and the stored runs, from GET /v1/evals. The judge's
// rubric and the three arms of the three-way test are fixed text; their results are pending while the reply says so.

import { el } from "./dom.js";

const RUBRIC = ["Every claim rests on a cited fact.", "The cause follows from the evidence, and is not just stated.", "The report says what it does not know.",
  "Each action follows from the finding.", "A busy reader gets the point in the first two sentences."];
const ARMS = ["The agent with tools, as today", "One model call with every fact", "One model call with the unusual facts only"];

/** Builds the tab into `host` from the evals reply `E`, or says why there is none. */
export function evals(host, E, problem) {
  if (!E) return host.append(el("div", { class: "pending mt16" }, el("b", { text: "pending" }), problem));
  const dots = (hit, all, cls) => el("div", { class: "dots" }, Array.from({ length: all }, (_, i) => el("i", { class: i < hit ? cls : "" })));
  // The dots are a picture of the reply's own "18 of 38": the page counts them out, and writes the reply's text.
  const [hit, all] = E.detector.flagged.split(" of ").map(Number), [bad, quiet] = E.detector.false_flags.split(" of ").map(Number);
  const pending = (status, text) => status === "pending" ? el("div", { class: "pending" }, el("b", { text: "pending" }), text) : null;
  host.append(el("div", { class: "egrid" },
    el("div", { class: "tile e5" }, el("span", { class: "label", text: "Layer 1 · statistics, no model" }), el("h3", { text: "Does it find the slowdown?" }),
      dots(hit, all, "y"), el("p", { text: `${E.detector.flagged} planted slowdowns of 3 times were flagged.` }),
      dots(bad, quiet, "bad"), el("p", { text: `${E.detector.false_flags} quiet periods were flagged by mistake.` })),
    el("div", { class: "tile e7 bg-eval" }, el("span", { class: "label", text: "Layer 3 · the agent, on repositories it never saw" }), el("h3", { text: "Does it name the right cause?" }),
      el("table", {}, el("tr", {}, ["Model", "Right cause", "Holds back", "First try", "Cost", "Time"].map((h) => el("th", { text: h }))),
        E.agent.map((a) => el("tr", {}, [a.model, a.cause, a.restraint, a.first_try, a.cost, a.seconds].map((v) => el("td", { text: v })))))),
    el("div", { class: "tile e7" }, el("span", { class: "label", text: "The judge" }), el("h3", { text: "Is the explanation any good?" }),
      el("p", { text: "A second model will grade each report on this rubric:" }), el("ol", { class: "rub" }, RUBRIC.map((r) => el("li", { text: r }))),
      pending(E.judge.status, "We test the judge first, on reports that we broke on purpose and on 20 human labels. Its scores go here.")),
    el("div", { class: "tile e5" }, el("span", { class: "label", text: "The three-way test" }), el("h3", { text: "Does the agent loop earn its keep?" }),
      el("ol", { class: "rub" }, ARMS.map((a) => el("li", { text: a }))), pending(E.ablation.status, "The same cases, three ways, graded by planted cause and by the judge.")),
    el("div", { class: "tile e12 bg-hot" }, el("span", { class: "label", text: `From ${E.runs.count} stored runs · ${E.runs.cost} in all` }), el("h3", { text: "What is weak, said plainly" }),
      el("ul", { class: "weak" }, E.weak.map((w) => el("li", { text: w }))))));
}
