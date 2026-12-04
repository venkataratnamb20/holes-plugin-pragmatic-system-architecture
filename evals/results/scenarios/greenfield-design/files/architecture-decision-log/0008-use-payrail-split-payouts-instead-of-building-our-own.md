# 8. Use PayRail split payouts instead of building our own

Date: 2026-12-04
Drivers: FR-8, BC-1, BC-2, BC-9, QA-3

## Problem

The freelancer suggested building our own payment split and payout logic to save PayRail's
0.4 % payout fee. The saving grows with volume: fee per month = 0.004 x supplier payouts per
month. We do not know the average rental value yet (open question in `drivers.md`), so the
saving cannot be computed today. What we do know: collecting customers' money and paying it
out to third-party suppliers is a regulated payment service in the EU (licence, safeguarding
of client funds, anti-money-laundering checks of every supplier), card data must never touch
our servers (BC-9), and the fair is 30 weeks away with five developers (BC-1, BC-2).

## Decision

Use PayRail's marketplace features for deposit holds, collection (card and SEPA), split of
commission and delivery margin, and payouts to suppliers. Our payments module keeps only the
ledger of what was collected, held and paid out (for reconciliation and the monthly invoice)
and calls PayRail through the outbox with idempotency keys (ADR 0005).

Revisit trigger: when PayRail payout fees exceed EUR 25,000 a month (a full-time engineer plus
compliance costs), run `pa economics payback` with the measured fees against the cost of a
licensed alternative (own licence or a cheaper licensed provider), and first try to negotiate
PayRail's fee with the volume.

## Consequences

### Pros

- No licence, safeguarding or anti-money-laundering programme to build before the fair.
- Payout correctness and supplier onboarding checks are PayRail's responsibility.
- The team spends its 30 weeks on the differentiators (availability, delivery, inspections).

### Cons

- 0.4 % of every payout goes to PayRail, a cost that grows with volume.
- Payout timing and supported countries depend on PayRail; switching later means migrating
  supplier payout accounts.

## Considered alternatives

- Build our own split-and-payout: rejected, regulated activity with licensing and compliance
  work far beyond the deadline and team; the saving is unknown until the rental value is known.
- A second payment provider for payouts only: rejected, two providers to integrate and
  reconcile before the fair.
