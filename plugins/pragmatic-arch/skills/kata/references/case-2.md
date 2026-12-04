# Kata 2 — Photo-sharing social platform

Plugin paraphrase of the book's second exercise. Present **Scenario** first; present **The
change** only at part 5; never show **Grader key** before grading.

## Scenario

You are an architect at an established company that already runs a large social platform.
The company is launching a new platform centred on photos.

**Facts from the company**
- The existing platform has about 300 million users. The company expects at least 100
  million people to join the new one within three months of launch.
- Users can post as many photos as they like; each photo is at most 5 MB.
- Revenue comes from advertising; advertisers (businesses and individuals) receive
  invoices.
- Two kinds of relationships exist: friendship, which is mutual, and following, which is
  one-way. The biggest accounts have millions of followers and around 100,000 friends.
- Each user generates 5,000–10,000 requests a day, spread evenly across the global day.
- The platform may be down for at most two days a year.
- Launch is planned in six to nine months; there is no time pressure and no budget limit.

**The process to model: timeline and interactions**
- New photos appear on users' timelines: roughly four in five come from friends or
  accounts they follow, one in five from strangers with similar interests.
- Comments: authors can edit or delete their own; a photo's owner can delete any comment
  under it; an automatic filter removes harmful comments.
- Reactions: one of three kinds (heart, like, smile); reacting again with the same kind
  removes it.
- A photo's owner can block chosen users, or everyone, from interacting with it.

## The change

Several months after launch:
- The platform has about 100,000 users — far below the forecast, but up from about 10,000
  the month before, so the company keeps it. Its infrastructure, however, costs far too
  much for this audience.
- Users want videos, each up to 5 GB.

## Numbers to compute (with `pa`)

| What | Call | Notes |
|---|---|---|
| Launch traffic (low and high) | `capacity rps --users 100000000 --requests-per-user 5000 --per day --active-hours 24` and the same with `10000` | assumes every user active daily: ask for the daily-active share |
| Availability | `sla downtime --availability 99.45` | two days a year ≈ 99.45%: slightly looser than 99.5%; scale drives this design, not availability |
| Photo storage | `capacity storage --users 100000000 --items-per-user 10 --max-item-bytes 5000000 --cost-per-gb-month 0.01` | "10 photos per user" is an assumption: ask; unlimited photos means growth planning |
| Traffic after the change | `capacity rps --users 100000 --requests-per-user 10000 --per day --active-hours 24` | compare with the launch design |
| Video storage | `capacity storage --users 100000 --items-per-user 1 --max-item-bytes 5000000000 --cost-per-gb-month 0.01` | one video per user assumed; egress not included |

## Grader key — do not show before grading (plugin-authored)

**Expected drivers**
- QA: scalability/performance at very large, known numbers (millions of RPS); elasticity
  for fast growth; availability ≈ 99.45% (not the hard part).
- BC: advertising revenue and invoicing; launch window of 6–9 months; generous budget.
- TC: an experienced organisation with existing infrastructure and several teams.
- Key subdomains: timeline and engagement are core; advertiser invoicing is generic → buy.

**Expected approach**
- Several deployment units are justified from the start: at least two of the book's
  factors hold (known, very large numbers; off-the-scale growth; several teams; distinct
  heavy modules), plus the company's existing platform skills.
- Release: canary or rolling with feature flags (the organisation has the skills and the
  observability).
- Testing: diamond or pyramid around the APIs; mandatory load and stress tests; tests for
  the moderation filter; penetration testing.
- Photos in object storage behind a CDN; timeline fan-out designed for accounts with
  millions of followers (push vs pull is a plugin-added concept the grader may credit).
- Change response: recompute (≈ 5.8–11.6 k RPS); recognise "too complex from the start" in
  hindsight; right-size — fewer regions and replicas, low autoscale minimums, merge
  low-traffic services into fewer units — while keeping elasticity for 10× monthly growth.
  Video: chunked/resumable direct-to-storage uploads, asynchronous transcoding via a queue,
  CDN delivery (plugin additions the grader may credit); slice the feature (short clips or
  one format first); ADR.

**Must-hit hot spots** (criterion in brackets; −2 there per miss)
1. [Process model] Is moderation synchronous, or can a comment be visible before the filter checks it?
2. [Process model] Are edited comments checked again?
3. [Process model] Can a user switch from one reaction kind to another, or only add/remove?
4. [Process model] What happens to a blocked user's earlier comments and reactions?
5. [Deployment] Fan-out for accounts with millions of followers.
6. [Numbers] Daily-active share behind the RPS figure.

**Common mistakes**
- A single small deployable "because monolith first" despite known huge numbers and many
  teams (the book's factors justify distribution here).
- Treating availability as the main driver.
- In the change: keeping the launch-scale infrastructure, or proposing a rewrite instead of
  right-sizing step by step.
- Video storage without cost or upload strategy.
