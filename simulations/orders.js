import http from "k6/http";
import { check, sleep } from "k6";

const gateway = __ENV.BLACKBOX_GATEWAY_URL || "http://127.0.0.1:8101";
const profile = __ENV.BLACKBOX_LOAD_PROFILE || "steady";
const bound = (value, low, high, fallback) => {
  const number = Number(value);
  return Number.isFinite(number) ? Math.min(high, Math.max(low, Math.round(number))) : fallback;
};
const seconds = bound(__ENV.BLACKBOX_LOAD_SECONDS, 5, 120, 20);
const limit = bound(__ENV.BLACKBOX_LOAD_VUS, 1, 24, 4);
const durations = `${seconds}s`;
const profiles = {
  steady: { executor: "constant-vus", vus: limit, duration: durations, gracefulStop: "8s" },
  bursty: { executor: "ramping-vus", startVUs: 1, stages: [
    { target: limit, duration: `${Math.floor(seconds / 3)}s` },
    { target: limit, duration: `${Math.ceil(seconds / 3)}s` },
    { target: 1, duration: `${Math.ceil(seconds / 3)}s` },
  ], gracefulRampDown: "5s", gracefulStop: "8s" },
  concurrent: { executor: "constant-arrival-rate", rate: limit, timeUnit: "1s", duration: durations,
    preAllocatedVUs: limit, maxVUs: limit, gracefulStop: "8s" },
};
if (!Object.hasOwn(profiles, profile)) throw new Error("BLACKBOX_LOAD_PROFILE must be steady, bursty, or concurrent");

export const options = { scenarios: { [profile]: profiles[profile] }, thresholds: { checks: ["rate>0.95"] } };

export function setup() {
  const response = http.post(`${gateway}/auth/token`, JSON.stringify({ username: "operator", password: "blackbox-demo" }), {
    headers: { "Content-Type": "application/json" }, timeout: "5s",
  });
  if (response.status !== 200) throw new Error(`Demo authentication returned HTTP ${response.status}`);
  return { token: response.json("access_token") };
}

export default function ({ token }) {
  const draw = Math.random();
  const expected = draw < 0.04 ? 401 : draw < 0.08 ? 422 : 202;
  const response = http.post(`${gateway}/orders`, JSON.stringify({ product: "relay", quantity: expected === 422 ? 0 : 2 }), {
    headers: { Authorization: `Bearer ${expected === 401 ? "invalid-demo-token" : token}`, "Content-Type": "application/json" },
    responseCallback: http.expectedStatuses(expected), tags: { scenario: expected === 202 ? "valid" : "validation" },
    timeout: "9s",
  });
  check(response, { "expected order status": (value) => value.status === expected });
  if (profile !== "concurrent") sleep(0.35 + Math.random() * 0.5);
}
