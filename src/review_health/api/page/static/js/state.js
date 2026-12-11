// What the page holds between its parts: the setup reply, the chosen period, the custom period, and the stage's timers.

export const S = {
  setup: { github_token: false, model_key: false, bundled: [], stored: [] }, // GET /v1/setup
  period: null, // the chosen suggested period, of `periodRepo`
  periodRepo: "",
  useCustom: false,
  custom: { days: 14, end: "" }, // a period of `days` days that ends the day before `end`, as `to` does
  timers: [],
  run: 0, // the number of the latest analysis: an older one's replies are dropped
};

export const RM = matchMedia("(prefers-reduced-motion: reduce)").matches;
