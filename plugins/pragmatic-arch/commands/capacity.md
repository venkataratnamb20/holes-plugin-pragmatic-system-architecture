---
description: "Answer an SLA, traffic, instance, storage, runway or cost question with the pragmatic-arch calculators."
argument-hint: "[question]"
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, Bash(sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" *)
---

# /pragmatic-arch:capacity — calculator front-end

Question: $ARGUMENTS (empty → ask which number the user needs and for what decision).

Load skill `pragmatic-arch:capacity-and-sla` for formulas, downtime conventions and worked
examples. Rule: every number in the answer comes from a `pa` call shown to the user.

## Pick the calculator
All rows run as `sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" <group> <calc> …`; before the first use of
a calculator run it with `--help` for the exact flags.

| Question about | `group calc` |
|---|---|
| downtime allowed by an availability target | `sla downtime --availability A` |
| the same for an SLA covering business hours only | `sla downtime --availability A --hours-per-day H --days-per-week D` |
| availability of dependent services | `sla composite --expr "serial(A, parallel(B, C))"` |
| how many deploys fit the downtime budget | `sla budget --availability A --deploys-per-month N --downtime-per-deploy-min M` (add the window flags and `--deploys-outside-window` for off-hours deploys) |
| what downtime costs at each number of nines | `sla downtime-cost --availability A B --revenue-per-hour R` |
| requests per second from users or daily volume | `capacity rps` (report average, peak and the 3× check) |
| instances needed | `capacity instances --rps X --latency-ms L` |
| storage growth and its cost | `capacity storage` |
| when the current setup hits its limit | `capacity runway` |
| migration payback | `economics payback` |
| licence vs build break-even | `economics license` |
| is a new component worth its running cost | `economics component-share` |

## Inputs
- `environment` block in `docs/architecture/environment.md` (`rps_avg`, `rps_peak`, `sla`,
  `budget_monthly`) as defaults — say which inputs came from it.

## Do
1. Restate the question with units; list assumptions; ask only for inputs that change the result.
2. Run the calculator(s); show each command and its output.
3. Answer in one short paragraph: the number, what it means for the decision at hand, and its
   sensitivity (re-run with the pessimistic input when an assumption is shaky).

## Done when
- The user has the number, the calculator that produced it, and the assumptions behind it.
- Nothing was written to disk; numbers worth keeping are routed to `/pragmatic-arch:environment`.

Next: /pragmatic-arch:environment
