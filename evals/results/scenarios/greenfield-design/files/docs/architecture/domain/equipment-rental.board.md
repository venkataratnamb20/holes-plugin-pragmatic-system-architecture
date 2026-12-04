# Board: Equipment rental (provisional, from the founder brief)
Level: big-picture
State: to-be
Session: none yet. Drafted by the architect from BRIEF.md on 2026-12-04 as the seed for the
first Big Picture Event Storming (see case-profile.md). Every lane is a hypothesis.

## Lane: Onboard company
E: Company registered
E: Credit limit granted [p]
X: KreditKompass
E: Company verified [p]
HS: Is a credit limit granted once at onboarding and refreshed, or checked per booking above EUR 5,000?

## Lane: List fleet
E: Machine listed
E: Rental price set
E: Blackout dates set
HS: Do rental chains import their fleet in bulk from their own systems?

## Lane: Track machine availability
E: Engine hours reported
X: FleetBridge
E: Machine location reported
X: FleetBridge
E: Machine found idle
HS: How stale may a telematics reading be before a machine is shown as "unknown"?

## Lane: Book equipment
E: Booking requested [p]
E: Credit check passed
X: KreditKompass
E: Deposit held
X: PayRail
E: Delivery slot reserved
X: MapGrid
E: Booking confirmed by supplier [p]
E: Booking declined by supplier
E: Rental contract signed [p]
X: InkPoint
HS: May a booking above EUR 5,000 wait as pending when the credit check is unavailable?

## Lane: Hand over and return inspection
E: Delivery job assigned
E: Machine delivered
E: Hand-over inspection recorded [p]
E: Machine returned
E: Return inspection recorded [p]
E: Damage reported
HS: Who decides damage when the photos are ambiguous?

## Lane: Resolve damage dispute
E: Dispute opened
E: Dispute decided [p]
E: Damage charged

## Lane: Invoice and pay out
E: Rental completed
E: Monthly invoice issued [p]
E: Credit note issued
E: Payment received
X: PayRail
E: Supplier paid out [p]
X: PayRail
