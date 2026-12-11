// How this works: the diagram page. A click on a part, or Enter on it, shows its gist and its "In depth" text. The
// texts in depth are templates in the page, cloned as nodes; no text is parsed as markup.

const G = {
  repo: ['the source', 'A public repository on GitHub.', ['Contributors open pull requests, review them and file issues. That history is all the tool needs.', 'It reads numbers and times, never a title or a comment. So no text that a stranger wrote can reach the model.'], [['6', 'bundled repositories work with no token']]],
  store: ['pre-processing', 'One sync, one local file.', ['A sync copies the history into a SQLite file on your machine. Every later step reads this file only, so no answer waits on GitHub.'], [['3.5 MB', 'holds a year of astral-sh/uv'], ['6 of 6', 'signals matched a second count through another GitHub interface']]],
  signals: ['pre-processing', '13 signals for each period.', ['Speed, reviewers, how reviews happen, and volume. Each signal is one number for the period, and one for each of the 8 periods before it.'], [['13', 'signals, in four groups']]],
  stats: ['no model', 'Statistics find the outlier.', ['Each signal is compared with its own past: the 8 periods before. The distance is measured in units of how much that past normally moves. Past a threshold, the signal is unusual.'], [['18 of 38', 'planted slowdowns of 3 times were flagged'], ['1 of 48', 'quiet periods were flagged by mistake']]],
  finding: ['the hand-over', 'The finding: facts with IDs.', ['Each number becomes a fact with a stable ID, a unit and a verdict. The agent may cite a fact only by its ID. That is what makes every later check possible.'], [['2 of 13', 'signals were unusual in the demo period']]],
  tools: ['agent harness', 'Three read-only tools.', ['The model asks for more facts: the history of one signal, a breakdown by reviewer or by size of change, the pull requests of the period. A tool can read the store and nothing else.'], [['5', 'tool reads in a median run'], ['8', 'is the cap on tool calls']]],
  ledger: ['agent harness', 'The ledger: every fact of this run.', ['Each fact that the first message or a tool returns goes into the ledger, with the step that returned it. The check accepts a fact only if the ledger holds it.'], [['20', 'facts are cited in the report of the demo']]],
  model: ['agent harness', 'The model explains the outlier.', ['This is the one place where a language model works. It reads the finding, asks for the facts it needs, and writes what changed, why, and what to do.', 'The bench shows that three models, from $0.005 to $0.124 a run, name the cause about as often. A three-way test will say whether the tool loop beats one plain call.'], [['2 turns', 'in a median run'], ['pending', 'the three-way test of the loop']]],
  report: ['agent harness', 'A typed report, with blanks for the numbers.', ['The model never writes a number. It writes a blank that names a fact. It gives each possible cause a verdict: supported, ruled out, or still possible.'], [['0', 'numbers in a report come from the model']]],
  check: ['agent harness', 'Code has the last word.', ['Every blank must name a fact in the ledger. No digit may be typed into the text. Each verdict must fit what its facts show.', 'A report that fails gets one repair turn. A second failure ends in a plain report that code writes itself.'], [['29 of 37', 'first reports passed the check']]],
  insight: ['what you see', 'The insight, stored with its run.', ['Code writes each number into its blank and saves the report with its steps and its transcript. The page shows it, and every number opens the fact behind it.', 'A run has an identity: repository, period, data version, model and prompt version. The same request again returns the stored run, and costs nothing.'], [['$0.136', 'was the cost of the demo run'], ['pending', 'the transcript is being added to the store']]],
  caps: ['agent harness', 'Caps, and no checkpoints.', ['A run may take at most 12 model turns, 8 tool calls, 90 seconds and 1 dollar. A cap that is hit ends the run with a plain report from code.', 'A run takes about half a minute, so it has no checkpoint. An interrupted run starts again from the beginning.'], [['25.9 s', 'is a median run of claude-opus-5-5'], ['$0.124', 'is its median cost']]],
  snapshots: ['evaluation harness', 'Real history, with no names.', ['Six repositories, about a year each, as committed files. Every login is replaced by a made-up name. Three repositories are for tuning, and three are kept back for the final score.'], [['6', 'repositories'], ['3', 'kept back until every setting was frozen']]],
  plant: ['evaluation harness', 'Plant one known problem.', ['Real history has no answer key. So the bench takes a quiet period and plants one problem with a known cause: a slowdown, a reviewer who stops, bots that take over. Then it runs the same code, unchanged.'], [['7', 'kinds of plant'], ['380', 'cases on the kept-back repositories']]],
  layers: ['evaluation harness', 'Three layers, so a wrong answer has an address.', ['Layer 1 asks whether the statistics flag the plant. Layer 2 asks whether the cause rules could support the right cause at all. Layer 3 asks whether the agent names it.'], [['11 of 21', 'planted causes named by the agent'], ['28 of 31', 'wrong answers trace to two cause rules, not to the model']]],
  judge: ['evaluation harness', 'A judge for the explanation.', ['A label is not enough: the wording is what a reader acts on. A second model will grade each report on a rubric.', 'First we test the judge itself, on reports that we broke on purpose and on 20 human labels.'], [['pending', 'the judge and its scores']]],
  gate: ['evaluation harness', 'The gate keeps a score from falling.', ['Every score is saved as a baseline. One command measures them all again and fails if any score is worse. So a later change cannot lower a score without anyone seeing it.'], [['56', 'scores are held by the gate']]],
};
const $ = (s) => document.querySelector(s);
const el = (tag, attrs = {}, ...kids) => { const n = document.createElement(tag); for (const [k, v] of Object.entries(attrs)) { if (k === 'class') n.className = v; else if (k === 'text') n.textContent = v; else n.setAttribute(k, v); } for (const kid of kids.flat(Infinity)) if (kid != null) n.append(kid); return n; };
function show(key) {
  const [kind, title, text, meas] = G[key];
  document.querySelectorAll('.hit').forEach((h) => h.classList.toggle('on', h.dataset.k === key));
  $('#gist').replaceChildren(
    el('div', { class: 'tile fadein' }, el('span', { class: 'label', text: kind }), el('h2', { text: title }), text.map((t) => el('p', { text: t }))),
    el('div', { class: 'tile fadein' }, el('span', { class: 'label', text: 'What we measured' }), el('ul', { class: 'meas' }, meas.map(([n, t]) => el('li', {}, el('b', { text: n }), t)))));
  const deep = document.getElementById('deep-' + key), host = $('#deep');
  host.replaceChildren(el('span', { class: 'label', text: 'In depth · ' + title }));
  if (deep) host.append(deep.content.cloneNode(true));
  host.hidden = !deep;
}
document.querySelectorAll('.hit').forEach((h) => { h.addEventListener('click', () => show(h.dataset.k)); h.addEventListener('keydown', (event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); show(h.dataset.k); } }); });
// data in motion: one dot per path, each on its own beat
if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
  const NS = 'http://www.w3.org/2000/svg', host = document.getElementById('packets');
  [['p-sync', 1.5, 0], ['p-a', 1.2, .5], ['p-b', 1.2, .9], ['p-c', 1.2, 1.3], ['p-first', 2.6, 1.6], ['p-ask', 1.4, .2], ['p-read', 1.5, .8], ['p-facts', 1.4, 1.2],
   ['p-rep', 1.2, 2.2], ['p-chk', 1, 2.6], ['p-out', 1, 3], ['p-e1', 1.2, 0], ['p-e2', 1.2, .6], ['p-e3', 1.1, 1.2]].forEach(([id, dur, begin]) => {
    const dot = document.createElementNS(NS, 'circle'); dot.setAttribute('r', '4.5'); dot.setAttribute('class', 'pk');
    const move = document.createElementNS(NS, 'animateMotion'); move.setAttribute('dur', dur + 's'); move.setAttribute('begin', begin + 's'); move.setAttribute('repeatCount', 'indefinite');
    const path = document.createElementNS(NS, 'mpath'); path.setAttribute('href', '#' + id); move.append(path); dot.append(move); host.append(dot);
  });
}
show(new URLSearchParams(location.search).get('k') || 'model');
