// Words for the API's names, and calendar labels. The page writes no number of a fact: each comes from the API as
// text. Dates are UTC days, as the API's periods are.

/** The four groups of the signals tile, each signal with its name, in the order the tile shows them. */
export const GROUPS = [
  ["Speed", ["median_first_review_wait_hours", "median_time_to_merge_hours", "median_review_to_merge_hours"]],
  ["Reviewers", ["reviews_done", "active_reviewers", "top_two_review_share"]],
  ["How reviews happen", ["bot_review_share", "unreviewed_merge_share", "median_change_size_lines"]],
  ["Volume", ["prs_opened", "prs_merged", "issues_opened", "issues_closed"]],
];

const SIGNALS = {
  median_first_review_wait_hours: ["Median wait for a first review", "pull requests"],
  median_time_to_merge_hours: ["Median time to merge", "merged pull requests"],
  median_review_to_merge_hours: ["First review to merge", "merged pull requests"],
  reviews_done: ["Reviews done", "review pairs"],
  active_reviewers: ["Active reviewers", "reviewers"],
  top_two_review_share: ["Top-two review share", "review pairs"],
  bot_review_share: ["Bot review share", "reviews"],
  unreviewed_merge_share: ["Unreviewed-merge share", "merged pull requests"],
  median_change_size_lines: ["Median change size", "pull requests"],
  prs_opened: ["Pull requests opened", "pull requests"],
  prs_merged: ["Pull requests merged", "pull requests"],
  issues_opened: ["Issues opened", "issues"],
  issues_closed: ["Issues closed", "issues"],
};

/** What a signal is called. */
export const signalName = (signal) => SIGNALS[signal]?.[0] ?? signal.replaceAll("_", " ");

/** What a signal's sample size counts, such as "pull requests". */
export const countedItems = (signal) => SIGNALS[signal]?.[1] ?? "items";

/** A status or a cause as words: `too_few` is "too few". */
export const words = (name) => name.replaceAll("_", " ");

/** A cause's name as a heading: `bots_reviewed_instead` is "Bots reviewed instead". */
export const causeName = (cause) => words(cause).replace(/^./, (first) => first.toUpperCase());

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAY = 86400000;
const utc = (iso) => Date.UTC(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, Number(iso.slice(8, 10)));

/** A day `2026-11-10` as "Nov 10". */
export const day = (iso) => `${MONTHS[Number(iso.slice(5, 7)) - 1]} ${Number(iso.slice(8, 10))}`;

/** A day `2026-12-09` as "9 Dec 2026". */
export const longDay = (iso) => `${Number(iso.slice(8, 10))} ${MONTHS[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`;

/** The day `days` after `iso`, as `YYYY-MM-DD`. */
export const addDays = (iso, days) => new Date(utc(iso) + days * DAY).toISOString().slice(0, 10);

/** How many days a period [from, to) holds. */
export const daysOf = (from, to) => Math.round((utc(to) - utc(from)) / DAY);

/** Today, as the API's periods count days. */
export const today = () => new Date().toISOString().slice(0, 10);

/** A period's label, as the suggestions name it: "Nov 10 to Nov 24". */
export const periodLabel = (from, to) => `${day(from)} to ${day(to)}`;
