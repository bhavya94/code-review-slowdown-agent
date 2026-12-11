// The service's API, from this origin only. Every reply is JSON; an error reply has the service's one shape:
// {"error": {"code": "...", "message": "...", "details": {}}}.

const OWNER = /^[A-Za-z0-9][A-Za-z0-9-]{0,38}$/;
const NAME = /^[A-Za-z0-9._-]{1,100}$/;

/** The path of a repository, `/v1/repos/{owner}/{name}`, or null for text that is not `owner/name`. */
export function repoPath(repo) {
  const parts = repo.trim().split("/");
  // The server checks the name too. "." and ".." are refused here, because a browser resolves them in a path.
  if (parts.length !== 2 || !OWNER.test(parts[0]) || !NAME.test(parts[1]) || [".", ".."].includes(parts[1])) {
    return null;
  }
  return `/v1/repos/${encodeURIComponent(parts[0])}/${encodeURIComponent(parts[1])}`;
}

/** `path` with the period as its query: `?from=...&to=...`. */
export function withPeriod(path, period) {
  return `${path}?${new URLSearchParams({ from: period.from, to: period.to })}`;
}

/** A reply as `{status, body}`, or `{status: 0, body: null}` when the server could not be reached. */
export async function call(path, method = "GET") {
  try {
    const response = await fetch(path, { method, headers: { Accept: "application/json" } });
    return { status: response.status, body: await response.json().catch(() => null) };
  } catch {
    return { status: 0, body: null };
  }
}

/** The error of a reply that is not 2xx, in the service's shape, with a message for any other failure. */
export function errorOf(reply) {
  if (reply.body && reply.body.error && typeof reply.body.error.message === "string") return reply.body.error;
  const message = reply.status === 0 ? "The service did not answer. Is it running?"
    : `The service replied ${reply.status}.`;
  return { code: "no_reply", message, details: {} };
}

/** A reply that failed, as an error to throw: `failed.error` holds the service's error. */
export class Failed extends Error {
  constructor(reply) {
    const error = errorOf(reply);
    super(error.message);
    this.error = error;
  }
}

/** A 2xx reply as `{status, body}`, or a thrown `Failed`. */
export async function get(path, method = "GET") {
  const reply = await call(path, method);
  if (reply.status < 200 || reply.status > 299) throw new Failed(reply);
  return reply;
}

export const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
