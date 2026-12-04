# Availability: DoS/DDoS exposure — category `dos-exposure`

## The four parts

**Scenario.** A financial API sized for 200 RPS receives 2,000 RPS (a 10× overload). It
fails at once; autoscaling cannot catch up because every second brings another wave. At
$10,000 of revenue per minute, ten minutes down costs $100,000. With unbounded autoscaling
the attack also inflates the cloud bill; a small niche blog has been hit with a large
bandwidth bill the same way. Public storage can be abused with mass uploads.

**Why it happens.** No defence layer at all — common in startups where one small team owns
code, infrastructure, security and observability at once. Large organisations usually get
these layers from a dedicated infra team.

**Prevention (in this order).**
1. **Monitoring** that shows the attack's characteristics (sources, routes, rates); without
   it you only see "down".
2. **Rate limiting** at an API gateway (the book's example: allow 100 RPS). Excess requests
   are refused, legitimate users keep working, the team gains time. It is not a full
   defence on its own.
3. **Edge protection**: a third-party edge service (e.g. Cloudflare) or a WAF on-prem.
4. **Cap autoscaling** (maximum instances, concurrency limits) and add **budget alerts**.

**Misconception.** "We are too small to be a target." Size does not protect you; automated
attacks and abuse hit small sites too.

## Numbers

| Quantity | Formula | Example |
|---|---|---|
| Overload factor | attack RPS ÷ capacity RPS | 2,000 ÷ 200 = 10× |
| Downtime loss (book) | revenue per minute × minutes down | $10,000 × 10 = $100,000 |
| Unserved backlog while scaling (plugin) | (attack RPS − capacity RPS) × scale-up seconds | (2,000 − 200) × 120 = 216,000 requests |
| Autoscale cost exposure (plugin) | max instances × hourly price × attack hours | 300 × $0.50 × 24 = $3,600 a day |

Compute availability budgets with the calculators (`sla downtime`, `sla budget`) from the
`capacity-and-sla` skill rather than by hand.

## What `pa` flags

| Signal | Precision |
|---|---|
| No rate-limiting library or gateway throttling anywhere (slowapi, flask-limiter, express-rate-limit, @nestjs/throttler, bucket4j, AddRateLimiter, …) | medium (the limit may live in a gateway outside the repo — ask) |
| IaC gateway stage without throttling; no WAF or rate-based rule | medium |
| Unbounded autoscaling: very high `maxReplicas`, ASG `max_size`, Lambda without reserved concurrency, Cloud Run without max instances, containers without resource limits | medium |
| Anonymous write access to storage (`Principal: "*"` with put, `allUsers` object creator, public containers) | high |
| No alerting or budget resources | low |
| Body parsers without size limits; list endpoints without pagination (plugin) | low |

## Verify by hand

- Ask where rate limiting lives (gateway, ingress, CDN) and at what value; compare it with
  the designed capacity from `environment.md`.
- Check autoscale maximums against the budget; confirm a budget alert exists.
- Check that monitoring would show per-route and per-source rates.

## DoS and cost guardrails sheet

| Item | Value |
|---|---|
| Designed capacity (RPS, from Step 3) | |
| Gateway rate limit (per client / global) | |
| Autoscale min / max | |
| Budget alert threshold | |
| Monitoring signals and alerts | |
| Edge provider / WAF | |
| Runbook link | |

## ADR candidates

- "Rate limiting at the API gateway"
- "Edge protection with a CDN/WAF in front of public routes"
- "Cap autoscaling at N instances with a budget alert at $X"
