// The result: the live stage of the Insights tab, filled from the service's replies. Its order is fixed: the status
// lines, then the headline and the signals, then the agent's steps, then the cause and what to do once code checked
// the report. The page formats no fact: every number on screen is a string from a reply. It only writes calendar days.

import { Failed, call, get, repoPath, wait, withPeriod } from "./api.js";
import { $, $$, el } from "./dom.js";
import { defaultPeriod } from "./landing.js";
import { RM, S } from "./state.js";
import { GROUPS, causeName, countedItems, day, daysOf, longDay, periodLabel, signalName, words } from "./words.js";

const WAIT = "median_first_review_wait_hours";
const CAVEAT = "On the bench this figure did no better than one fixed number.";
let T = null, D = null; // the tiles, and the replies they show
let onTab = () => {}, onReady = () => {};

/** `fn` decides what a click on a tab or a "→" link opens: main.js passes its own `tab`. */
export const tabsWith = (fn) => { onTab = fn; };
/** `fn` runs once a report is on screen, so the other tabs can be built from it. */
export const readyWith = (fn) => { onReady = fn; };
const later = (ms, fn) => S.timers.push(setTimeout(fn, RM ? 0 : ms));
export const stop = () => { S.timers.forEach(clearTimeout); S.timers = []; };

function status(text, done) {
  const host = $("#status"); host.className = "status" + (done ? " done" : "");
  host.replaceChildren(...[el("span", { class: "spin" }), el("span", { text }), done ? null : el("button", { class: "skip", type: "button", text: "Skip", onclick: skip })].filter(Boolean));
}

/* ---------- the tiles ---------- */
function factButtons(raw, evidence) {
  const out = []; let end = 0;
  for (const match of raw.matchAll(/\{\{(fact|center|score|n):([^}]+)\}\}/g)) {
    const [whole, kind, id] = match, fact = evidence[id];
    out.push(raw.slice(end, match.index), el("button", { type: "button", class: "fact", text: fact.shown[kind], onclick: (event) => pop(event.currentTarget, fact) }));
    end = match.index + whole.length;
  }
  out.push(raw.slice(end)); return out;
}
function pop(anchor, fact) {
  $$(".pop").forEach((p) => p.remove()); $$(".fact.on").forEach((f) => f.classList.remove("on"));
  anchor.classList.add("on");
  const box = anchor.getBoundingClientRect();
  const row = (name, value) => value == null ? [] : [el("dt", { text: name }), el("dd", { text: value })];
  const card = el("div", { class: "pop", role: "dialog", "aria-label": "The fact behind this number" },
    el("div", { class: "id", text: fact.id }),
    el("dl", {}, row("value", fact.shown.fact), row("usual", fact.shown.center), row("score", fact.shown.score), row("status", fact.judgment?.status), row("counted", fact.shown.n),
      row("from", fact.step === 0 ? "the first message" : `step ${fact.step}, ${fact.tool}`)),
    el("a", { href: "#", text: "See it in the agent trace →", onclick: (event) => { event.preventDefault(); card.remove(); onTab("trace"); } }));
  document.body.append(card);
  card.style.setProperty("left", Math.max(12, Math.min(window.innerWidth - 332, box.left + window.scrollX - 20)) + "px");
  card.style.setProperty("top", (box.bottom + window.scrollY + 10) + "px");
  setTimeout(() => document.addEventListener("click", function away(event) {
    if (card.contains(event.target) || event.target === anchor) return;
    card.remove(); anchor.classList.remove("on"); document.removeEventListener("click", away);
  }), 0);
}

const SHORT = { [WAIT]: "wait", reviews_done: "reviews" };
const SPLIT = { size_band: "size", author_group: "author group", kind: "kind", reviewer: "reviewer" };
const short = (signal) => SHORT[signal] ?? signalName(signal).toLowerCase();
const listed = (items) => items.length > 1 ? `${items.slice(0, -1).join(", ")} and ${items.at(-1)}` : items[0];

/** What a run of calls of one tool asked for, in words: "wait by size, kind and author group". */
function asked(calls) {
  if (calls[0].tool === "signal_history") return calls.map((c) => `${short(c.input.signal)} over 9 periods`).join(", ");
  if (calls[0].tool === "list_pull_requests") return calls.map((c) => `pull requests, ${words(c.input.order ?? "any")} first`).join(", ");
  if (calls[0].tool !== "breakdown") return calls.map((c) => JSON.stringify(c.input)).join(", ");
  const bySignal = new Map();
  for (const c of calls) bySignal.set(c.input.signal, [...(bySignal.get(c.input.signal) ?? []), SPLIT[c.input.split] ?? words(c.input.split)]);
  return [...bySignal].map(([signal, splits]) => `${short(signal)} by ${listed(splits)}`).join(", ");
}

/** The agent tile's lines, each `[final word, text]`, from the run's steps: of a finished run, or of one that runs. */
function agentLines() {
  const { finding: F, run: I } = D, run = I.report?.run;
  const lines = [["done", `Read the finding: 13 signals, ${F.shown.unusual} unusual`]];
  const steps = I.steps, said = new Map(I.transcript.map((entry) => [entry.number, entry])); let submitted = 0;
  for (let i = 0; i < steps.length; i++) {
    const step = steps[i];
    if (step.kind === "tool" && step.tool !== "submit_report") {
      const calls = [step];
      while (steps[i + 1]?.kind === "tool" && steps[i + 1].tool === step.tool) calls.push(steps[++i]);
      // One call shows the server's count; for several, the page adds up the counts of the calls it names.
      const facts = calls.length === 1 ? step.shown.facts : String(calls.reduce((sum, c) => sum + c.fact_ids.length, 0));
      lines.push(["done", `${step.tool}${calls.length > 1 ? " × " + calls.length : ""}: ${asked(calls)} → ${facts} facts`]);
    } else if (step.tool === "submit_report") {
      const errors = said.get(step.number)?.checker_errors ?? run?.checker_errors[submitted] ?? []; submitted++;
      lines.push(["done", "Wrote the report with blanks where the numbers go"]);
      lines.push(errors.length ? ["failed", `Code found an error and sent the report back: ${errors[0]}`]
        : ["passed", "Code checked every fact and verdict, then wrote the numbers in"]);
    }
  }
  if (run?.kind === "template") {
    if (run.reason === "no_model_key") lines.push(["skipped", "No model key is set, so no model ran"]);
    lines.push(["template", "Code wrote the report from the finding alone"]);
  }
  if (run) lines.at(-1)[2] = "last"; // the line that ends a finished run
  return lines;
}

function tiles() {
  const { finding: F, run: I, evals: E } = D, R = I.report, run = R?.run, template = run?.kind === "template";
  const head = F.signals.find((s) => s.signal === (F.headline ?? WAIT));
  const history = [...head.baseline, head.fact].map((fact, i) => ({ value: fact.value ?? 0, shown: (i === 8 ? head : fact).shown.fact, label: day(fact.id.split("/").at(-1)) }));
  const top = Math.max(...history.map((h) => h.value));
  const big = (text) => text.replace(" hours", " h");
  const num = el("span", { class: "num", id: "num", text: big(head.shown.fact) });
  const cap = el("div", { class: "cap", id: "cap", text: `${head.shown.n} ${countedItems(head.signal)} counted · ${F.shown.still_waiting_for_first_review} still wait for a first review` });
  const capHome = cap.textContent;
  const bars = el("div", { class: "bars", onmouseleave: () => { num.textContent = big(head.shown.fact); cap.textContent = capHome; $$(".bar").forEach((b) => b.classList.remove("sel")); } },
    history.map((h, i) => {
      const bar = el("button", { type: "button", class: "bar" + (i === 8 ? " now" : ""), "aria-label": `${h.label}: ${h.shown}`,
        onmouseenter: (event) => scrub(event.currentTarget, h, i), onfocus: (event) => scrub(event.currentTarget, h, i) });
      bar.style.setProperty("--h", `${(top > 0 ? h.value / top * 100 : 0).toFixed(1)}%`); // a bar's height, not a number on screen
      return bar;
    }));
  function scrub(bar, h, i) { $$(".bar").forEach((b) => b.classList.toggle("sel", b === bar)); num.textContent = big(h.shown); cap.textContent = i === 8 ? "this period" : `baseline period from ${h.label}`; }
  const evidence = Object.fromEntries((R?.evidence ?? []).map((item) => [item.id, item]));
  const named = R?.report.likely_cause !== "none";
  const waiting = (kind, label) => el("div", { class: `tile wait ${kind}` }, el("span", { class: "label", text: label }));
  const evalsBody = E ? [
    el("div", { class: "ev3" }, el("div", {}, el("span", { class: "n", text: E.agent[0].cause }), el("span", { class: "what", text: "planted causes that the agent named" })),
      el("div", {}, el("span", { class: "n", text: E.detector.flagged }), el("span", { class: "what", text: "planted slowdowns that the statistics flagged" })),
      el("div", {}, el("span", { class: "n", text: E.agent[0].first_try }), el("span", { class: "what", text: "first reports that passed the code check" }))),
    el("p", { class: "weakline", text: "Weak spot: " + E.weak[0] })] : el("div", { class: "pending" }, el("b", { text: "pending" }), D.evalsError);
  return {
    num: el("div", { class: "tile wait t-num" }, el("span", { class: "label", text: `What changed · ${signalName(head.signal)}` }),
      el("div", { class: "numrow" }, num, el("span", {}, el("span", { class: "usual", text: "usual " + (head.shown.center ?? "not available").replace(" hours", " h") }), el("span", { class: "pill", text: F.headline ? words(head.status) : "nothing unusual in this period" }))),
      bars, el("div", { class: "barlabels" }, history.map((h) => el("span", { text: h.label }))), cap),
    cause: !R ? waiting("t-cause", "Why · the likely cause") : el("div", { class: "tile wait t-cause" }, el("span", { class: "label", text: "Why · the likely cause" }),
      el("h2", { text: template ? "Code wrote this report." : named ? causeName(R.report.likely_cause) + "." : "No cause named." }),
      el("p", {}, factButtons(R.report.summary, evidence)),
      el("p", { class: "conf" }, R.shown.confidence ? [el("b", { text: "bench confidence " + R.shown.confidence }), CAVEAT] : R.confidence_note)),
    todo: !R ? waiting("t-do", "What to do") : el("div", { class: "tile wait t-do" }, el("span", { class: "label", text: "What to do" }),
      R.rendered.actions.length ? el("ol", { class: "actions" }, R.rendered.actions.map((a) => el("li", { text: a })))
        : el("p", { text: template ? "No action is suggested: code wrote this report, and only the agent suggests actions." : "The agent suggested no action." })),
    agent: el("div", { class: "tile wait t-agent" }, el("span", { class: "label", text: template && !I.steps.length ? "How the agent got there · no model ran" : !run ? `How the agent got there · ${I.model}` : `How the agent got there · ${I.model} · ${run.shown.seconds} · ${run.shown.cost}` }),
      el("ol", { class: "steps" }, agentLines().map(([final, text, last]) => el("li", { class: last ?? "" }, el("span", { class: "s", "data-final": final, text: final }), el("span", { text })))),
      run ? el("div", { class: "facts3" }, [`${run.shown.model_turns} model turns`, `${run.shown.read_tool_calls} tool reads`, template ? "code wrote the report" : run.repairs ? `${run.shown.repairs} repair` : "the first report passed the check"].map((t) => el("span", { text: t }))) : null,
      el("a", { class: "more", href: "#", text: "Open the full trace →", onclick: (event) => { event.preventDefault(); onTab("trace"); } }), el("div", { class: "prog" })),
    signals: el("div", { class: "tile wait t-signals" }, el("span", { class: "label", text: "All 13 signals, against the 8 periods before" }),
      GROUPS.map(([group, names], g) => { const rows = names.map((name) => F.signals.find((s) => s.signal === name)).filter(Boolean), odd = rows.filter((s) => s.status === "unusual").length;
        return el("details", { class: "group", open: g === 0 }, el("summary", {}, el("span", { text: group }), el("small", {}, odd ? `${odd} unusual` : "all usual", el("b", { class: "pm", text: "+" }))),
          el("div", { class: "rows" }, rows.map((s) => el("div", { class: "row" }, el("span", { text: signalName(s.signal) }), el("span", { text: s.shown.fact }), el("span", { text: "usual " + (s.shown.center ?? "not available") }),
            el("span", { class: s.status === "unusual" ? "hot" : "", text: words(s.status) }))))); })),
    evals: el("div", { class: "tile wait t-evals" }, el("span", { class: "label", text: "Can you trust it? · evals" }), evalsBody,
      el("a", { class: "more", href: "#", text: "Open the evals →", onclick: (event) => { event.preventDefault(); onTab("evals"); } })),
  };
}

/* ---------- the stage ---------- */
const fill = (tile) => { tile.classList.remove("wait"); tile.classList.add("live"); };
function playAgent(done) {
  const items = $$(".steps li", T.agent); let i = 0;
  const step = () => {
    if (i >= items.length) return done();
    const li = items[i], s = $(".s", li); li.classList.add("on"); s.textContent = "running";
    later(680, () => { s.textContent = s.dataset.final; li.classList.add("done"); i++; T.agent.style.setProperty("--p", i / items.length); later(200, step); });
  };
  step();
}
function doneText() {
  const run = D.run.report.run, found = D.finding.headline ? "found the outlier" : "found nothing unusual";
  if (run.kind === "template") return `Done. Statistics ${found}. ${run.reason === "no_model_key" ? "No model key is set" : "The agent did not finish"}, so code wrote the report.`;
  return `Done. Statistics ${found}, the agent ${D.run.report.report.likely_cause !== "none" ? "explained it" : "named no cause"}, and code checked the report: passed.`;
}
function finish() {
  stop();
  Object.values(T).forEach(fill);
  $$(".steps li", T.agent).forEach((li) => { li.classList.add("on", "done"); $(".s", li).textContent = $(".s", li).dataset.final; });
  T.agent.style.setProperty("--p", 1);
  status(doneText(), true);
}
function skip() { D.skipped = true; if (T && D.run.report) finish(); }
const checkedText = () => D.run.report.run.kind === "template" ? "Code wrote the report from the finding alone." : "Code checked the report: passed. Writing the numbers in.";

/** Builds the tiles and plays the stage. A stored run plays its steps one by one; a live run shows each as it arrives. */
function play() {
  T = tiles(); $("#insights").replaceChildren(T.num, T.cause, T.todo, T.agent, T.signals, T.evals);
  if ((RM || D.skipped) && D.run.report) return finish();
  status(`Reading the store: ${D.finding.shown.pull_requests} pull requests, ${D.finding.shown.reviews} reviews`);
  later(1000, () => status("Measuring 13 signals over 9 periods. Plain statistics, no model."));
  later(1900, () => { fill(T.num); fill(T.signals); });
  if (D.live) return later(2900, () => { status("The agent is at work."); fill(T.agent); D.staged = true; if (D.run.report) arrived(D.run); });
  const template = D.run.report.run.kind === "template" && !D.run.steps.length;
  later(2900, () => { status(template ? "No model key is set, so code writes the report." : "The agent is at work: a stored real run, replayed."); fill(T.agent);
    playAgent(() => { status(checkedText()); later(500, () => fill(T.cause)); later(800, () => fill(T.todo)); later(1100, () => { fill(T.evals); finish(); }); }); });
}

/** A new reply of a live run: its agent tile again, with every step so far; at the end, the cause and what to do. */
function arrived(body) {
  D.run = body;
  if (!T || !D.staged) return;
  const fresh = tiles(), keep = ["num", "signals", "evals"];
  for (const [name, tile] of Object.entries(fresh)) {
    if (keep.includes(name)) continue;
    if (name === "agent") { fill(tile); $$(".steps li", tile).forEach((li) => { li.classList.add("on", "done"); }); }
    T[name].replaceWith(tile); T[name] = tile;
  }
  const items = $$(".steps li", T.agent).length;
  T.agent.style.setProperty("--p", body.report ? 1 : items / (items + 1));
  if (!body.report) return;
  $("#mode").textContent = modeText(body, true); onReady();
  if (D.skipped || RM) return finish();
  status(checkedText()); later(500, () => fill(T.cause)); later(800, () => fill(T.todo)); later(1100, () => { fill(T.evals); finish(); });
}

/* ---------- the replies ---------- */
function modeText(body, live) {
  const run = body.report?.run;
  if (run?.kind === "template") return run.reason === "no_model_key" ? "Written by code: no model key is set" : "Written by code: the agent did not finish";
  return live ? "Live run" : `Replay of a stored run from ${longDay(body.started_at)}, by ${body.model}`;
}

/** Follows a running investigation until it ends. `seen` gets each reply, so a live run shows its steps. */
async function follow(link, mine, seen) {
  for (;;) {
    const body = (await get(link)).body;
    if (mine !== S.run) return null;
    seen(body);
    if (body.status !== "running") return body;
    await wait(1000);
  }
}

/** The investigation of the period. With no model key: the newest stored report from a model, or else the template
 * that the server writes. With a key: a new run, followed live, or the stored one when the same run exists. */
async function investigation(path, period, mine) {
  const runs = withPeriod(`${path}/review-health/investigations`, period);
  if (!S.setup.model_key) {
    const stored = (await get(runs)).body.find((run) => run.report_kind === "model" && run.status === "done");
    if (stored) return { body: (await get(stored.link)).body, live: false };
  }
  const started = await get(runs, "POST");
  if (started.status === 200) return { body: started.body, live: false };
  if (!S.setup.model_key) return { body: await follow(started.body.link, mine, () => {}), live: false }; // the template
  let first = true;
  const body = await follow(started.body.link, mine, (now) => {
    if (first) { first = false; D.run = now; D.live = true; $("#mode").textContent = "Live run"; $("#mode").hidden = false; play(); }
    else if (now.status === "running") arrived(now);
  });
  return body && { body, live: true };
}

/** Loads a repository that the store does not hold: a bundled snapshot in a few seconds, or a sync from GitHub. */
async function load(repo, path, mine) {
  const bundled = S.setup.bundled.includes(repo) && !S.setup.github_token;
  status(bundled ? `Loading the bundled snapshot of ${repo}. This takes a few seconds.` : `Copying ${repo} from GitHub. A first copy can take some minutes.`);
  let state = (await get(`${path}/sync`, "POST")).body;
  while (state.status === "running" && mine === S.run) { await wait(2000); state = (await get(`${path}/sync`)).body; }
  if (state.status !== "done") throw new Failed({ status: 500, body: { error: { code: state.error_code ?? "sync_failed", message: `The copy of ${repo} did not finish: ${words(state.error_code ?? state.status)}.` } } });
  S.setup.stored = [...new Set([...S.setup.stored, repo])];
}

function fail(error) {
  stop();
  const gap = error.code === "not_covered";
  $("#status").className = "status";
  $("#status").replaceChildren(el("span", { text: gap ? "This period is outside the store." : "The request failed." }));
  $("#insights").replaceChildren(el("div", { class: "tile live e12 bg-hot" }, el("span", { class: "label", text: gap ? "Not in the store" : "Something went wrong" }),
    el("h2", { text: gap ? "The store does not cover this period." : "The service could not answer." }),
    el("p", { text: error.message }),
    el("a", { class: "more", href: "/", text: gap ? "Choose another period →" : "Start a new analysis →" })));
}

/** Opens the result of `choice` ({repo, from, to}): loads what the store lacks, then plays the stage. `period` gets
 * the period once it is known, so the address can name it. */
export async function run(choice, period) {
  stop(); const mine = ++S.run; T = null; D = { skipped: false };
  const path = repoPath(choice.repo);
  $("#crumb").replaceChildren(choice.repo); $("#mode").hidden = true;
  $("#insights").replaceChildren(); $("#trace").replaceChildren(); $("#evals").replaceChildren();
  try {
    if (!S.setup.stored.includes(choice.repo)) await load(choice.repo, path, mine);
    let chosen = choice.from && choice.to ? { from: choice.from, to: choice.to } : null;
    if (!chosen) {
      const suggestions = (await get(`${path}/suggestions`)).body.periods;
      chosen = await defaultPeriod(path, suggestions);
      if (!chosen) throw new Failed({ status: 409, body: { error: { code: "not_covered", message: `The store does not hold enough history of ${choice.repo} for a period of 2 weeks and its 8 periods before.` } } });
    }
    if (mine !== S.run) return;
    period(chosen);
    $("#crumb").replaceChildren(choice.repo, el("small", { text: `${periodLabel(chosen.from, chosen.to)} · ${daysOf(chosen.from, chosen.to)} days, against the 8 periods before` }));
    status("Reading the store.");
    const [finding, evals] = await Promise.all([get(withPeriod(`${path}/review-health`, chosen)), call("/v1/evals")]);
    D.finding = finding.body; D.evals = evals.status === 200 ? evals.body : null; D.evalsError = evals.body?.error?.message ?? "";
    const found = await investigation(path, chosen, mine);
    if (!found?.body || mine !== S.run) return;
    if (!found.body.report) throw new Failed({ status: 500, body: { error: { code: found.body.status, message: `The investigation ended ${found.body.status}, with no report. Start a new analysis to try again.` } } });
    if (found.live) return arrived(found.body); // the stage plays already
    D.run = found.body; D.live = false;
    $("#mode").textContent = modeText(D.run, false); $("#mode").hidden = false;
    play(); onReady();
  } catch (error) {
    if (mine !== S.run) return;
    fail(error instanceof Failed ? error.error : { code: "page_error", message: String(error) });
  }
}

/** The replies of the result on screen, for the other tabs; null before they arrive. */
export const shown = () => (D?.run?.report ? D : null);
