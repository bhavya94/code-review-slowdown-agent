// Part 1, the period: the headline signal in words, one signal over the 9 periods as bars, and the 13 signals as
// tiles. Every number comes from the finding, written by the service's renderer (`shown`); the page computes no
// statistic and formats no fact.

import { el, show, svg } from "./dom.js";
import { countedItems, periodStart, periodWords, signalName, statusWord, tickLabel } from "./format.js";

const FIRST_CHOICE = "median_first_review_wait_hours"; // when no signal is unusual
const HEIGHT = 250;
const MARGIN = { top: 22, right: 16, bottom: 46, left: 56 };
let resizing = null; // redraws the bars when the column's width changes

function statusChip(status) {
  return el("span", { class: `status status-${status}` }, el("span", { class: "dot", "aria-hidden": "true" }),
    statusWord(status));
}

function headline(finding, entry) {
  const said = entry.shown;
  const { still_waiting_for_first_review: waiting, still_open: open } = finding.caveats; // two whole counts
  return [
    el("p", { class: "headline" }, `${signalName(entry.signal)}: ${said.fact}. `,
      said.center === undefined ? "No usual value." : `Usual: ${said.center}.`),
    el("p", { class: "verdict" }, statusChip(entry.status), said.score === undefined ? "" : `, score ${said.score}`,
      `, from ${said.n} ${countedItems(entry.signal)}`),
    finding.headline === null ? el("p", {}, "No signal is unusual in this period.") : null,
    el("p", { class: "quiet" }, `${String(waiting)} pull requests still wait for a first review, and `,
      `${String(open)} are still open. One that still waits can only raise the median wait later.`),
  ];
}

/** Clean steps for the value axis, from 0 to at least `most`. A share's steps are whole percents. */
function ticks(most, unit) {
  if (!(most > 0)) return [0, 1];
  const rough = most / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  const share = unit === "share";
  const nice = (share && power < 0.1 ? [1, 2, 5, 10] : [1, 2, 2.5, 5, 10]).map((m) => m * power);
  const step = Math.max(nice.find((size) => size >= rough), share ? 0.01 : 0);
  const steps = [];
  for (let k = 0; steps.length === 0 || steps.at(-1) < most; k += 1) steps.push(Number((k * step).toPrecision(12)));
  return steps;
}

/** A bar with a rounded data end and a square foot on the baseline. */
function barPath(x, top, width, bottom) {
  const r = Math.min(4, width / 2, (bottom - top) / 2);
  return `M${x},${bottom}V${top + r}Q${x},${top} ${x + r},${top}H${x + width - r}Q${x + width},${top} ${x + width},`
    + `${top + r}V${bottom}Z`;
}

function barChart(finding, entry, width, readout, selection) {
  const unit = entry.fact.unit;
  const facts = [...entry.baseline, entry.fact];
  const said = [...entry.baseline.map((fact) => fact.shown), entry.shown];
  const periods = [...finding.baseline, finding.period];
  const steps = ticks(Math.max(0, ...facts.map((fact) => fact.value ?? 0), entry.center ?? 0), unit);
  const plot = { width: width - MARGIN.left - MARGIN.right, height: HEIGHT - MARGIN.top - MARGIN.bottom };
  const y = (value) => MARGIN.top + plot.height * (1 - value / steps.at(-1));
  const slot = plot.width / facts.length;
  const barWidth = Math.min(24, slot * 0.55);
  const chart = svg("svg", { class: "bars", width, height: HEIGHT, viewBox: `0 0 ${width} ${HEIGHT}`, role: "group",
    "aria-label": `${signalName(entry.signal)} in the 8 baseline periods and this period` });
  for (const step of steps) {
    chart.append(svg("line", { class: "grid", x1: MARGIN.left, x2: width - MARGIN.right, y1: y(step), y2: y(step) }),
      svg("text", { class: "tick", x: MARGIN.left - 8, y: y(step), "text-anchor": "end",
        "dominant-baseline": "middle" }, tickLabel(step, unit === "share")));
  }
  chart.append(svg("text", { class: "tick", x: 4, y: 12 }, { hours: "hours", lines: "lines" }[unit] ?? ""));
  facts.forEach((fact, i) => {
    const middle = MARGIN.left + slot * (i + 0.5);
    const current = i === facts.length - 1;
    const words = `${periodWords(periods[i])}: ${said[i].fact}, from ${said[i].n} `
      + `${countedItems(entry.signal)}${current ? `. This period, ${statusWord(entry.status)}` : ""}`;
    const choose = () => selection.choose(periods[i]);
    const bar = svg("g", { class: current ? "bar current" : "bar", tabindex: 0, role: "button", "aria-label": words,
      "aria-pressed": String(periods[i] === selection.period), "data-period": periods[i], on: {
        pointerenter: () => { readout.textContent = words; }, focus: () => { readout.textContent = words; },
        click: choose, keydown: (event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            choose();
          }
        } } });
    bar.append(svg("rect", { class: "hit", x: middle - slot / 2, y: MARGIN.top - 8, width: slot,
      height: plot.height + MARGIN.bottom }));
    if (fact.value === null) {
      bar.append(svg("text", { class: "missing", x: middle, y: y(0) - 6, "text-anchor": "middle" }, "none"));
    } else if (fact.value > 0) {
      bar.append(svg("path", { class: "fill", d: barPath(middle - barWidth / 2, y(fact.value), barWidth, y(0)) }));
    }
    if (current && fact.value !== null) {
      bar.append(svg("text", { class: "value", x: middle, y: y(fact.value) - 7, "text-anchor": "middle" },
        said[i].fact));
    }
    const label = periodStart(periods[i]);
    const [first, second] = slot >= 56 ? [label, current ? "this period" : ""] : label.split(" ");
    bar.append(svg("text", { class: "label", x: middle, y: y(0) + 18, "text-anchor": "middle" }, first),
      svg("text", { class: "label", x: middle, y: y(0) + 34, "text-anchor": "middle" }, second),
      svg("rect", { class: "mark", x: middle - 14, y: HEIGHT - 5, width: 28, height: 3, rx: 1.5 }));
    chart.append(bar);
  });
  chart.append(svg("line", { class: "axis", x1: MARGIN.left, x2: width - MARGIN.right, y1: y(0), y2: y(0) }));
  if (entry.center !== null) {
    chart.append(svg("line", { class: "center", x1: MARGIN.left, x2: width - MARGIN.right, y1: y(entry.center),
      y2: y(entry.center) }));
  }
  return chart;
}

function legend(entry) {
  const item = (key, words) => el("span", {}, el("span", { class: `key ${key}`, "aria-hidden": "true" }), words);
  return el("p", { class: "legend quiet" }, item("key-past", "the 8 baseline periods"),
    item("key-current", "this period"), entry.shown.center === undefined ? null
      : item("key-center", `usual: ${entry.shown.center}, the median of the baseline`));
}

function tableView(finding, entry) {
  const said = [...entry.baseline.map((fact) => fact.shown), entry.shown];
  const periods = [...finding.baseline, finding.period];
  return el("details", { class: "table-view" }, el("summary", {}, "Show the values as a table"),
    el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Period"), el("th", {}, "Value"),
      el("th", {}, `From, ${countedItems(entry.signal)}`))),
    el("tbody", {}, said.map((strings, i) => el("tr", {}, el("td", {}, periodWords(periods[i])),
      el("td", {}, strings.fact), el("td", {}, strings.n))))));
}

function tiles(finding) {
  return el("ul", { class: "tiles", "aria-label": "The 13 signals" }, finding.signals.map((entry) => el("li",
    { class: "tile" }, el("span", { class: "tile-name" }, signalName(entry.signal)),
    el("span", { class: "tile-value" }, entry.shown.fact),
    el("span", { class: "tile-usual" }, entry.shown.center === undefined ? "no usual value"
      : `usual ${entry.shown.center}`), statusChip(entry.status))));
}

/** Show the finding in `body`. A click, or Enter, on a bar selects its period and calls `onSelect` with it. */
export function showPeriod(body, finding, onSelect) {
  const bySignal = new Map(finding.signals.map((entry) => [entry.signal, entry]));
  const first = bySignal.get(finding.headline ?? FIRST_CHOICE) ?? finding.signals[0];
  const select = el("select", { id: "signal" }, finding.signals.map((entry) => el("option",
    { value: entry.signal, selected: entry === first }, signalName(entry.signal))));
  const verdict = el("p", { class: "chart-verdict" });
  const figure = el("div", { class: "chart" });
  const readout = el("p", { class: "readout quiet" }, "Point at a bar, or move to it with Tab, to read it. Click it, "
    + "or press Enter, to list its pull requests below.");
  const table = el("div");
  let drawnWidth = 0;
  let chosen = finding.period;
  const selection = {
    get period() { return chosen; },
    choose(period) {
      chosen = period;
      for (const bar of figure.querySelectorAll(".bar")) {
        bar.setAttribute("aria-pressed", bar.dataset.period === period);
      }
      onSelect(period);
    },
  };

  function draw() {
    const entry = bySignal.get(select.value);
    const said = entry.shown;
    drawnWidth = figure.clientWidth;
    show(verdict, `This period: ${said.fact}`, said.center === undefined ? ". " : ` against a usual ${said.center}. `,
      statusChip(entry.status), entry.direction ? `, ${entry.direction}` : "",
      said.score === undefined ? "" : `, score ${said.score}`);
    if (entry.status === "not_available") {
      show(figure, el("p", { class: "missing-note" }, `${signalName(entry.signal)} is not available for this `
        + "repository, so there are no bars."));
      show(table);
      readout.hidden = true;
      return;
    }
    show(figure, barChart(finding, entry, drawnWidth, readout, selection), legend(entry));
    show(table, tableView(finding, entry));
    readout.hidden = false;
  }

  select.addEventListener("change", draw);
  show(body, headline(finding, first),
    el("div", { class: "chart-head" }, el("label", { for: "signal" }, "Signal"), select), verdict, figure, readout,
    table, el("h3", {}, "All 13 signals"), tiles(finding));
  draw();
  resizing?.disconnect();
  resizing = new ResizeObserver(() => {
    if (figure.clientWidth > 0 && figure.clientWidth !== drawnWidth) draw(); // 0 while the column is hidden
  });
  resizing.observe(figure);
}
