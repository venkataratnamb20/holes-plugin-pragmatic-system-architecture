# 6. Store contracts, invoices and photos write-once in S3

Date: 2026-12-04
Drivers: QA-3, QA-6, QA-7, BC-6, BC-7, BC-3, QA-9

## Problem

Inspection photos, signed contracts and invoices are the evidence in disputes and must not be
lost (QA-3). Invoices and contracts must be kept 10 years and be tamper-evident (BC-6); photos
3 years after the rental (BC-7). Volumes (`pa capacity storage`, 312 working days a year):
inspection photos 12.48 TB in year 1 and 121.68 TB by the end of year 3; contracts and invoices
973.44 GB over three years. At EUR 0.0245 per GB-month (assumed S3 Standard price) the year-3
photos alone cost 2,981.16 per month, 19.87 % of the EUR 15,000 year-3 budget
(`pa economics component-share`, "still a lot"). Foremen and drivers upload from sites with
bad connectivity (TC-5), 50 MB of photos per booking.

## Decision

- **Photos never pass through the application or the database.** The app compresses each
  photo to at most 2.5 MB, stores it locally, computes its SHA-256 hash, and uploads it with a
  pre-signed S3 URL (multipart and resumable). The inspection is marked complete only when
  the server has confirmed every object exists with the expected hash, size, capture time,
  GPS position and engine-hours reading (QA-6).
- **Two buckets** in eu-central-1 with versioning, encryption at rest (SSE-KMS), public access
  blocked, and S3 Object Lock:
  - `evidence-documents`: contracts and invoices (PDF and XRechnung XML), Object Lock
    compliance mode, 10 years; replicated to a second EU region.
  - `evidence-photos`: Object Lock governance mode for 3 years after the rental end;
    lifecycle to an infrequent-access tier after 90 days (the dispute window), deletion after
    the retention ends. The year-3 cost falls to 608.4 per month at EUR 0.005 per GB-month
    (`pa capacity storage ... --cost-per-gb-month 0.005`), 4.06 % of the year-3 budget.
- **Tamper evidence.** Each document's SHA-256 hash is stored in the owning module's table
  when the document is created; a quarterly job re-hashes a sample and compares.
- The database keeps metadata and keys only, never file bytes.

## Consequences

### Pros

- Evidence survives application bugs and stolen credentials: locked objects cannot be
  deleted or overwritten before their retention ends.
- Upload size and duration do not touch the API instances (no heavy operations in the unit).
- Storage cost is predictable and grows with bookings, not with traffic.

### Cons

- Object Lock compliance mode cannot be undone: a wrongly stored document stays for 10 years
  (storage cost only; GDPR erasure requests for documents under legal retention are answered
  with the legal-retention exemption, to be confirmed by the lawyers).
- Pre-signed uploads and the offline queue in the React Native app are extra work for the one
  frontend engineer.
- Cross-region replication doubles the cost of documents (47.7 per month in year 3 with 2
  copies, `pa capacity storage --replicas 2`).

## Considered alternatives

- Photos as database BLOBs: rejected, 12.48 TB in year 1 would make backups and restores
  (QA-3 restore within 1 hour) impossible.
- Upload through the Django API: rejected, 50 MB per booking over bad connections would tie
  up instances at the Monday peak.
- Cross-region replication of photos as well: deferred, Object Lock plus versioning already
  protect against deletion; revisit if the insurers demand a second copy.
