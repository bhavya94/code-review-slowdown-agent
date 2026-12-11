// Words for the API's names and periods. The page writes no number of a fact: each comes from the API as text.

/** What each signal is called, and what its sample size counts. */
const SIGNALS = {
  prs_opened: ["Pull requests opened", "pull requests"],
  prs_merged: ["Pull requests merged", "pull requests"],
  median_time_to_merge_hours: ["Median time to merge", "merged pull requests"],
  median_first_review_wait_hours: ["Median wait for a first review", "pull requests"],
  median_review_to_merge_hours: ["Median time from first review to merge", "merged pull requests"],
  reviews_done: ["Reviews done", "review pairs"],
  active_reviewers: ["Active reviewers", "reviewers"],
  top_two_review_share: ["Top-two review share", "review pairs"],
  unreviewed_merge_share: ["Unreviewed-merge share", "merged pull requests"],
  bot_review_share: ["Bot review share", "reviews"],
  median_change_size_lines: ["Median change size", "pull requests"],
  issues_opened: ["Issues opened", "issues"],
  issues_closed: ["Issues closed", "issues"],
};

export function signalName(signal) {
  return SIGNALS[signal]?.[0] ?? signal.replaceAll("_", " ");
}

export function countedItems(signal) {
  return SIGNALS[signal]?.[1] ?? "items";
}

/** A status as a word: `too_few` is "too few". Colour only adds to it. */
export function statusWord(status) {
  return status.replaceAll("_", " ");
}

/** An axis tick. Ticks are round numbers, so two places are enough; a share's tick is a percent. */
export function tickLabel(value, share = false) {
  const plain = Math.round(value * (share ? 10000 : 100)) / 100;
  return share ? `${plain}%` : String(plain);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The first day of a period `2026-11-10..2026-11-24`, as "Nov 10". */
export function periodStart(period) {
  const [, month, day] = period.slice(0, 10).split("-");
  return `${MONTHS[Number(month) - 1]} ${Number(day)}`;
}

/** A period `2026-11-10..2026-11-24` in words: "2026-11-10 up to 2026-11-24". */
export function periodWords(period) {
  return period.replace("..", " up to ");
}
