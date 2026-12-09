// Part 2, the pull requests of the selected period: one dot each, lines changed against hours to a first review, both
// on log scales. Each size and wait is the row's `shown` string. The reply holds no login, and the page shows none.

import { el, show, svg } from "./dom.js";
import { periodWords, tickLabel } from "./format.js";

const GITHUB = "https://github.com/";
const HEIGHT = 330;
const MARGIN = { top: 44, right: 18, bottom: 50, left: 70 }; // the top holds the band of those that still wait
const BAND_Y = 18;
let resizing = null; // redraws the dots when the column's width changes

/** The pull request's page, built from the checked repository name and an integer, never from other text. */
function pullLink(repo, number) {
  const [owner, name] = repo.split("/");
  if (!Number.isInteger(number) || number < 1 || !owner || !name) return null;
  return `${GITHUB}${encodeURIComponent(owner)}/${encodeURIComponent(name)}/pull/${number}`;
}

const waits = (row) => row.first_review_wait_hours === null && row.closed_at === null;
const unreviewed = (row) => row.first_review_wait_hours === null && row.closed_at !== null;
const yesNo = (flag) => (flag ? "yes" : "no");

function words(row) {
  const review = waits(row) ? "still waits for a first review" : unreviewed(row) ? "closed with no review"
    : `waited ${row.shown.first_review_wait_hours} for a first review`;
  return `${row.shown.size} changed, ${review}, ${row.state.toLowerCase()}. `
    + `Docs only: ${yesNo(row.docs_only)}. Touches tests: ${yesNo(row.touches_tests)}.`;
}

function numberLink(repo, row) {
  const link = pullLink(repo, row.number);
  return link ? el("a", { href: link, target: "_blank", rel: "noopener noreferrer" }, `#${row.number}`)
    : `#${row.number}`;
}

/** Powers of ten that cover `values`, at least one decade apart. */
function decades(values, fallback) {
  const positive = values.filter((value) => value > 0);
  const low = Math.floor(Math.log10(positive.length ? Math.min(...positive) : fallback[0]));
  const high = Math.max(low + 1, Math.ceil(Math.log10(positive.length ? Math.max(...positive) : fallback[1])));
  return Array.from({ length: high - low + 1 }, (_, k) => 10 ** (low + k));
}

function dotChart(repo, rows, width, readout) {
  const drawn = rows.filter((row) => !unreviewed(row));
  const xs = decades([1, ...drawn.map((row) => row.size)], [1, 10]);
  const ys = decades(drawn.map((row) => row.first_review_wait_hours).filter((wait) => wait !== null), [1, 10]);
  const plot = { left: MARGIN.left, right: width - MARGIN.right, top: MARGIN.top, bottom: HEIGHT - MARGIN.bottom };
  const along = (value, ticks, from, to) => from + (to - from) * (value > 0 ? Math.log10(value / ticks[0])
    / Math.log10(ticks.at(-1) / ticks[0]) : 0); // a zero is clamped to the axis edge
  const x = (value) => along(value, xs, plot.left, plot.right);
  const y = (value) => along(value, ys, plot.bottom, plot.top);
  const chart = svg("svg", { class: "dots", width, height: HEIGHT, viewBox: `0 0 ${width} ${HEIGHT}`, role: "group",
    "aria-label": "Pull requests by lines changed and hours to a first review" });
  for (const tick of xs) {
    chart.append(svg("line", { class: "grid", x1: x(tick), x2: x(tick), y1: plot.top, y2: plot.bottom }),
      svg("text", { class: "tick", x: x(tick), y: plot.bottom + 18, "text-anchor": "middle" }, tickLabel(tick)));
  }
  for (const tick of ys) {
    chart.append(svg("line", { class: "grid", x1: plot.left, x2: plot.right, y1: y(tick), y2: y(tick) }),
      svg("text", { class: "tick", x: plot.left - 8, y: y(tick), "text-anchor": "end", "dominant-baseline": "middle" },
        tickLabel(tick)));
  }
  chart.append(
    svg("line", { class: "axis", x1: plot.left, x2: plot.right, y1: plot.bottom, y2: plot.bottom }),
    svg("line", { class: "band", x1: plot.left, x2: plot.right, y1: BAND_Y, y2: BAND_Y }),
    svg("text", { class: "tick", x: plot.left - 8, y: BAND_Y, "text-anchor": "end", "dominant-baseline": "middle" },
      "still waits"),
    svg("text", { class: "title", x: (plot.left + plot.right) / 2, y: HEIGHT - 8, "text-anchor": "middle" },
      "lines changed, log scale"),
    svg("text", { class: "title", x: 0, y: 0, "text-anchor": "middle",
      transform: `translate(14 ${(plot.top + plot.bottom) / 2}) rotate(-90)` }, "hours to a first review, log scale"));
  for (const row of drawn) {
    const still = waits(row);
    const at = { cx: x(row.size), cy: still ? BAND_Y : y(row.first_review_wait_hours) };
    const link = pullLink(repo, row.number);
    const say = () => show(readout, numberLink(repo, row), `: ${words(row)}`);
    chart.append(svg(link ? "a" : "g", { class: "pull", tabindex: link ? null : 0, href: link,
      target: link ? "_blank" : null, rel: link ? "noopener noreferrer" : null,
      "aria-label": `Pull request ${row.number}: ${words(row)}`, on: { pointerenter: say, focus: say } },
    svg("circle", { class: "hit", ...at, r: 12 }),
    svg("circle", { class: still ? "dot waiting" : "dot", ...at, r: 4.5 })));
  }
  return chart;
}

function note(rows) {
  const count = (test) => rows.filter(test).length;
  const zeroLines = count((row) => row.size === 0 && !unreviewed(row));
  const zeroWait = count((row) => row.first_review_wait_hours === 0);
  const none = count(unreviewed);
  return el("p", { class: "quiet" }, "Both axes are logarithmic. A hollow dot on the top line still waits for a "
    + "first review, so it has no wait yet.",
  zeroLines ? ` On the left edge: ${zeroLines} with 0 lines changed.` : "",
  zeroWait ? ` On the bottom edge: ${zeroWait} with a wait of 0 hours.` : "",
  none ? ` Not drawn: ${none} closed with no review, which have no wait.` : "");
}

function tableView(repo, rows) {
  const head = ["Pull request", "Lines changed", "Wait for a first review", "State", "Docs only", "Touches tests"];
  return el("details", { class: "table-view" }, el("summary", {}, "Show the pull requests as a table"),
    el("div", { class: "scroll" }, el("table", {},
      el("thead", {}, el("tr", {}, head.map((name) => el("th", {}, name)))),
      el("tbody", {}, rows.map((row) => el("tr", {}, el("td", {}, numberLink(repo, row)),
        el("td", {}, row.shown.size),
        el("td", {}, waits(row) ? "still waits" : unreviewed(row) ? "no review"
          : row.shown.first_review_wait_hours),
        el("td", {}, row.state.toLowerCase()), el("td", {}, yesNo(row.docs_only)),
        el("td", {}, yesNo(row.touches_tests))))))));
}

/** Show the pull requests that opened for review in `period`, a string such as `2026-11-10..2026-11-24`. */
export function showPulls(body, repo, period, rows) {
  if (rows.length === 0) {
    show(body, el("p", {}, `No pull request opened for review from ${periodWords(period)}.`));
    return;
  }
  const intro = el("p", {}, `Opened for review from ${periodWords(period)}: ${String(rows.length)} pull `
    + "requests. Each dot is one; its number links to it on GitHub.");
  const figure = el("div", { class: "chart" });
  const readout = el("p", { class: "readout quiet" }, "Point at a dot, or move to it with Tab, to read it.");
  show(body, intro, figure, readout, note(rows), tableView(repo, rows));
  let drawnWidth = 0;
  resizing?.disconnect();
  resizing = new ResizeObserver(() => {
    if (figure.clientWidth > 0 && figure.clientWidth !== drawnWidth) { // 0 while the column is hidden
      drawnWidth = figure.clientWidth;
      show(figure, dotChart(repo, rows, drawnWidth, readout));
    }
  });
  resizing.observe(figure);
}
