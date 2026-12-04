# 3. Host on AWS managed services in Frankfurt

Date: 2026-12-04
Drivers: QA-1, QA-3, QA-4, QA-9, TC-2, TC-3, BC-3, BC-5

## Problem

The prototype runs on a PaaS with one PostgreSQL instance. QA-1 asks for 99.9 % in operating
hours and QA-3 for no lost booking, contract or photo. The team has EUR 100,000 AWS credits,
the CTO led an AWS migration, nobody has run Kubernetes (TC-3), and data must stay in the EU
(BC-5). The booking path must not depend on anything the team has to operate itself.
Composite availability of the proposed request path (`pa sla composite`):
`serial(alb:99.99, ecs_fargate:99.99, rds_multi_az:99.95)` = 99.930011 %, above the
99.9 % target with some margin for our own faults. (AWS SLA figures as published; confirm
them on the AWS SLA pages before quoting them to customers.)

## Decision

Run in AWS eu-central-1 (Frankfurt), one account per environment (staging, production),
everything defined in Terraform written by the DevOps freelancer and reviewed by the CTO:

- **Compute:** Amazon ECS on Fargate. `web` service with at least 2 tasks across 2
  availability zones behind an Application Load Balancer; `worker` service with 2 tasks.
  Scheduled scale-out to 6 web tasks (the year-1 3x figure, `pa capacity instances`) every
  Monday 05:30-09:30 and during March-May; CPU-based autoscaling otherwise.
- **Database:** Amazon RDS for PostgreSQL, Multi-AZ, automated backups with point-in-time
  recovery (35 days), encryption at rest, deletion protection. One mid-size instance; no read
  replica until measurements ask for one.
- **Objects:** Amazon S3 for photos and documents (ADR 0006), uploaded from the app with
  pre-signed URLs.
- **Operations:** CloudWatch logs and metrics, an external synthetic check every minute on
  search and booking (QA-1), error tracking hosted in the EU, AWS Budgets alerts at
  50 / 80 / 100 % of EUR 6,000.

## Consequences

### Pros

- No servers or cluster to patch; zone failover of database and application is handled by
  AWS, which suits 0.4 FTE DevOps.
- The proposed request path computes to 99.93 %, above QA-1.
- Credits cover the first year; Fargate and RDS scale up without a re-design (QA-5).

### Cons

- AWS lock-in for compute and storage APIs (accepted: QA-10 is deliberately low).
- Multi-AZ RDS roughly doubles the database bill compared with a single instance.
- Fargate costs more per CPU than self-managed EC2; accepted for the operating effort saved.
- Credits hide the real bill: without the budget alerts a surprise after the credits is likely.

## Considered alternatives

- Stay on the PaaS: rejected, one database instance without zone failover cannot carry QA-1.
- Amazon EKS (Kubernetes): rejected, Kubernetes 0/5 in the team (TC-3) and nothing in the
  numbers needs it.
- Self-managed EC2 with Docker Compose: rejected, patching, failover and scaling become ours.
- Aurora PostgreSQL instead of RDS PostgreSQL: deferred. Revisit if measured database
  failover time or load breaks QA-1 or QA-2.
