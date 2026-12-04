# Load and stress test skeletons (k6, Locust)

Starting points that encode the book's numbers: journeys per hot area, expected users plus
20–30% headroom, about 30 s per test, bursts by arrival rate, spikes of 2× or more, steps to
the breaking point. Replace URLs, payloads and numbers with the project's. Keep them in
`loadtest/` and wire the `load` profile into the pipeline stage chosen from the release block;
run `spike` and `steps` only on the stress triggers.

## k6 (`loadtest/checkout.js`)

```js
import http from "k6/http";
import { check, group, sleep } from "k6";

const BASE_URL = __ENV.BASE_URL || "https://staging.example.com";
const PROFILE = __ENV.PROFILE || "load";
const EXPECTED = Number(__ENV.EXPECTED_USERS || 10000); // concurrent users for this area
const TARGET = Math.ceil(EXPECTED * 1.25);               // +20–30% headroom (book)

const PROFILES = {
  // Load: ramp, ~30 s plateau at target, ramp down.
  load: {
    executor: "ramping-vus",
    startVUs: 0,
    stages: [
      { duration: "10s", target: TARGET },
      { duration: "30s", target: TARGET },
      { duration: "5s", target: 0 },
    ],
  },
  // Burst: most buyers arrive in the first seconds (e.g. 60% of 15,000 in 10 s ≈ 900/s).
  burst: {
    executor: "ramping-arrival-rate",
    startRate: 0,
    timeUnit: "1s",
    preAllocatedVUs: 2000,
    maxVUs: 12000,
    stages: [
      { duration: "10s", target: 900 },
      { duration: "20s", target: 50 },
    ],
  },
  // Stress spike: baseline → at least 2× → baseline. Does it cope, and for how long?
  spike: {
    executor: "ramping-vus",
    startVUs: 0,
    stages: [
      { duration: "30s", target: EXPECTED },
      { duration: "10s", target: EXPECTED * 2 },
      { duration: "60s", target: EXPECTED * 2 },
      { duration: "10s", target: EXPECTED },
      { duration: "30s", target: EXPECTED },
    ],
  },
  // Stress steps: raise the arrival rate every minute until the thresholds abort the run.
  steps: {
    executor: "ramping-arrival-rate",
    startRate: 50,
    timeUnit: "1s",
    preAllocatedVUs: 2000,
    maxVUs: 30000,
    stages: Array.from({ length: 10 }, (_, i) => ({ duration: "1m", target: 100 * (i + 1) })),
  },
};

export const options = {
  scenarios: { [PROFILE]: { ...PROFILES[PROFILE], exec: "checkoutJourney" } },
  thresholds: {
    // Pass criteria from the drivers (e.g. responses under 1 s).
    "http_req_duration{area:checkout}": [{ threshold: "p(95)<1000", abortOnFail: PROFILE === "steps" }],
    http_req_failed: [{ threshold: "rate<0.01", abortOnFail: PROFILE === "steps" }],
  },
};

export function checkoutJourney() {
  const tags = { area: "checkout" };
  const json = { headers: { "Content-Type": "application/json" }, tags };
  group("checkout journey", () => {
    check(http.get(`${BASE_URL}/`, { tags }), { "home 200": (r) => r.status === 200 });
    check(http.get(`${BASE_URL}/api/events?query=concert`, { tags }), { "search 200": (r) => r.status === 200 });
    check(http.get(`${BASE_URL}/api/events/42`, { tags }), { "event 200": (r) => r.status === 200 });
    const order = http.post(`${BASE_URL}/api/orders`, JSON.stringify({ eventId: 42, tickets: 2 }), json);
    check(order, { "order created": (r) => r.status === 201 });
  });
  sleep(1);
}
```

Run: `k6 run -e PROFILE=load -e EXPECTED_USERS=10000 -e BASE_URL=https://staging.example.com loadtest/checkout.js`.
For the `steps` profile the run stops at the first threshold breach: the arrival rate at that
moment approximates the breaking point. Very high user counts need several load generators or
a hosted runner.

## Locust (`loadtest/locustfile.py`)

```python
import os

from locust import HttpUser, LoadTestShape, between, task

PROFILE = os.getenv("PROFILE", "load")
EXPECTED = int(os.getenv("EXPECTED_USERS", "10000"))  # concurrent users for this area
TARGET = int(EXPECTED * 1.25)                         # +20–30% headroom (book)


class Shopper(HttpUser):
    wait_time = between(1, 3)

    @task
    def checkout_journey(self) -> None:
        self.client.get("/", name="home")
        self.client.get("/api/events?query=concert", name="search")
        self.client.get("/api/events/42", name="event page")
        with self.client.post("/api/orders", json={"eventId": 42, "tickets": 2},
                              name="checkout", catch_response=True) as response:
            if response.status_code != 201:
                response.failure(f"unexpected status {response.status_code}")


class Profile(LoadTestShape):
    """One shape per run, chosen by PROFILE: load, burst, spike or steps."""

    def tick(self):
        t = self.get_run_time()
        if PROFILE == "load":       # ramp 10 s, hold ~30 s, stop
            return (TARGET, TARGET / 10) if t < 40 else None
        if PROFILE == "burst":      # e.g. 9,000 users within 10 s, then hold briefly
            return (9000, 900) if t < 30 else None
        if PROFILE == "spike":      # baseline → 2× → baseline
            if t < 30:
                return (EXPECTED, EXPECTED / 10)
            if t < 100:
                return (EXPECTED * 2, EXPECTED)
            return (EXPECTED, EXPECTED) if t < 130 else None
        if PROFILE == "steps":      # +10% every minute until failures exceed 5%
            if t > 60 and self.runner.stats.total.fail_ratio > 0.05:
                return None         # breaking point reached: note the user count
            users = int(EXPECTED * (1 + 0.1 * (t // 60)))
            return (users, max(1, EXPECTED // 10)) if users <= EXPECTED * 3 else None
        return None
```

Run: `PROFILE=load EXPECTED_USERS=10000 locust -f loadtest/locustfile.py --headless --host https://staging.example.com --csv results/checkout`.
The CSV output feeds the stress and capacity record (breaking point, p95, failure ratio).

## Pipeline placement (from the `release` block)

| Automation | Load profile | Stress profiles |
|---|---|---|
| continuous-deployment | `load` for the changed areas on every production candidate | scheduled or before peak events |
| continuous-delivery | `load` when a candidate is promoted (nightly/weekly) | scheduled or before peak events |
| manual / scheduled releases | `load` before each release in staging/UAT | before MVP, before peaks, after heavy features |
