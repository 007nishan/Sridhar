# RDR Dashboard — System Design

## 1. Overview

The RDR Dashboard is an internal web application for the Last Mile
Delivery Quality Assurance team. Managers and leadership upload revert
case files in batches as part of their daily workflow; the application
recognises unique cases, persists them, and continuously updates a set
of role-aware quality KPIs. Auditors and managers can sign in at any
time and immediately see the metrics that matter to them — there is no
ad-hoc querying, no on-demand report generation, and no chase emails to
keep leadership informed.

The system is designed around a single guiding principle: **every
quality indicator a leader or auditor would otherwise have to ask for
should be one click away, and always current.** Every architectural
choice in this document is justified against that principle.

## 2. Use Cases

### UC-1 · Daily Batch Ingest by Leadership
A manager (or higher) signs in once a day, uploads one or more revert
case files, and confirms the load. Each upload is a self-contained
batch; the application identifies and merges unique cases across
batches without operator intervention.

### UC-2 · Always-On KPI Visibility for Leadership
Any manager, skip-manager, or higher leader can sign in at any time
and view live quality KPIs scoped to their span — by pipeline, by
auditor, by team, by week. The view is computed from the union of all
batches uploaded so far. No report is built or emailed; the page is
the report.

### UC-3 · Self-Service Performance Tracking for Auditors
An auditor can sign in at any time and see their own revert-case
repository over time: case volume trend, pre/post-appeal quality
trend, the pipeline(s) where they are weakest, and the reasons their
verdicts were overturned. This replaces the manual "ask my manager
for my numbers" loop.

### UC-4 · Case Lifecycle Audit Trail
Every batch upload is attributed to the uploader. Every change to a
case is recorded with who, when, and what changed. This satisfies the
operational requirement that every quality decision must be
reproducible after the fact.

## 3. Architectural Decisions

This section is organised by decision rather than by component. Each
decision states **what we chose**, **why it fits the use case**, and
the **tradeoff** we accepted.

### 3.1 Single web application, role-aware UI
- **Choice.** One Flask web application with role-based views
  (auditor, manager, skip-manager, admin), served from a single URL.
- **Why.** UC-2 and UC-3 require zero-friction "sign in and see"
  access for two distinct audiences. A single application keeps the
  authoritative copy of every case and every KPI, so an auditor's view
  and their manager's view are guaranteed to agree.
- **Tradeoff.** A single deployable means horizontal scale comes from
  running multiple instances behind a load balancer rather than from
  splitting the codebase into services. At the team's data volume that
  is the correct simplification.

### 3.2 Batch upload, recompute on read
- **Choice.** Files are uploaded as discrete batches by the manager.
  KPIs are not precomputed; they are derived on every page request
  from the union of all active batches.
- **Why.** UC-1 frames ingest as an event the manager owns. UC-2 and
  UC-3 require the dashboard to be **current the moment a batch
  finishes uploading**. Computing on read makes "freshness" automatic
  — there is no cache to invalidate and no pipeline that can lag
  behind the latest upload.
- **Tradeoff.** Each request does more database work than a system
  that serves precomputed aggregates. We accept this cost because the
  quality dataset for a single team fits comfortably in working memory
  and the gain in operational simplicity is substantial.

### 3.3 Unique-case recognition at ingest
- **Choice.** A case is identified by the natural composite key
  (address identifier, audit date, auditor). On batch ingest the most
  recent record for a given key wins, and previous records are
  retained as version history.
- **Why.** UC-1 says batches arrive iteratively and may overlap with
  previous batches. UC-4 requires every change to be reconstructable.
  A natural-key + version-history model satisfies both without
  requiring the uploader to dedupe by hand.
- **Tradeoff.** We carry a version history table that grows with
  every change. We accept this in exchange for full auditability.

### 3.4 Relational store
- **Choice.** Amazon RDS for PostgreSQL.
- **Why.** The dataset is highly relational (cases reference uploads,
  auditors reference managers, lifecycle rows reference cases) and the
  KPI queries are aggregate SQL — counts, ratios, time bucketing.
  PostgreSQL's window functions and date arithmetic let us express
  the rolling daily metrics directly in SQL, which keeps the
  application code thin. Choosing the managed RDS service means we do
  not own backups, patching, or failover.
- **Tradeoff.** Writes go through a single primary. The team's write
  volume (one batch per day, on the order of thousands of rows) is
  far below what a single RDS instance handles, so this is not a
  practical limit.

### 3.5 Object storage for raw uploads
- **Choice.** Amazon S3 stores the raw uploaded file alongside the
  parsed rows in the database.
- **Why.** UC-4 requires the original artifact to remain available for
  audit. S3 is the AWS-standard durable object store; it gives us
  versioning, server-side encryption, and lifecycle management out of
  the box. Keeping the raw file separately from the parsed rows means
  we can re-parse a batch if the parsing logic is ever corrected.
- **Tradeoff.** Two storage tiers (S3 + RDS) instead of one. The
  separation is worth it because the access patterns — bulk write of
  a binary blob versus row-level reads/writes — are fundamentally
  different.

### 3.6 Application Load Balancer at the edge
- **Choice.** AWS Application Load Balancer (ALB) terminates TLS and
  forwards plain HTTP to the application instances.
- **Why.** UC-2 needs the application reachable over a stable HTTPS
  hostname from the corporate network. ALB is the AWS-standard
  Layer-7 entry point; it handles certificate management,
  health-checked target groups, and graceful instance draining
  without us writing any of that ourselves.
- **Tradeoff.** ALB adds a regional dependency. We accept it because
  the alternative (running our own TLS-terminating reverse proxy on
  every instance) reproduces the ALB's logic with worse reliability.

### 3.7 Two compute instances behind the load balancer
- **Choice.** Two EC2 instances run the same web application; the
  ALB load-balances across them.
- **Why.** UC-2 requires the dashboard to be available whenever any
  leader signs in. Two instances let us patch, deploy, or restart one
  while the other continues serving — meeting the availability
  expectation without paying for an over-provisioned cluster. Two is
  also the minimum count an ALB needs to keep traffic flowing during a
  rolling deployment.
- **Tradeoff.** Two instances is the minimum, not the maximum. If
  team usage grows the same architecture scales by adding instances;
  no design change is required.

### 3.8 Identity attached to compute, not to people
- **Choice.** The EC2 instances assume an IAM role through their
  instance profile. The application uses that role's credentials to
  call RDS, S3, and CloudWatch. End-users authenticate against the
  application; they have no AWS credentials.
- **Why.** This follows the AWS Well-Architected *Security* pillar's
  least-privilege guidance. UC-2 and UC-3 require that an auditor
  signing in cannot reach RDS or S3 directly — they must go through
  the application, which scopes their view to what their role allows.
  Attaching the role to the instance, not the person, eliminates an
  entire class of credential-management problems.
- **Tradeoff.** A compromised instance would have the role's
  permissions. We mitigate by keeping the role's permissions narrow:
  the only data-plane actions it can perform are read/write against
  the specific RDS database and the specific S3 bucket, plus log
  emission to CloudWatch.

### 3.9 Centralised observability
- **Choice.** Amazon CloudWatch collects application logs and the
  EC2 / ALB / RDS service metrics.
- **Why.** UC-2 says leadership should not have to chase information.
  The same expectation applies to operations: when a page is slow or
  a batch fails, the on-call engineer must be able to answer "what
  happened" in one place. CloudWatch is the AWS-native answer that
  ships with the services we already use, so it integrates without
  custom agents.
- **Tradeoff.** Logs and metrics are retained for a bounded window
  (30 days for application logs). Anything required beyond that
  window is exported on demand.

## 4. High-Level Design

```mermaid
flowchart LR
  Operator[Operator] --> ALB[Application Load Balancer]
  ALB --> App[Web Application<br/>2 instances]
  App --> RDS[(Amazon RDS<br/>PostgreSQL)]
  App --> S3[(Amazon S3<br/>Uploads)]
  App --> CW[Amazon CloudWatch<br/>Logs · Metrics]
```

<!-- diagram:hld -->

### Per-component justification

- **Operator.** A signed-in human (manager, skip-manager, leader, or
  auditor) on the corporate network. The operator sits outside the
  AWS Cloud boundary because identity is established by corporate
  authentication, not by AWS IAM.
- **Application Load Balancer.** Single entry point for every request
  to the dashboard. It is the only resource holding the public TLS
  certificate, which means certificate rotation does not touch any
  application code.
- **Web Application (2 instances).** Stateless. Holds no session data
  on disk, so any instance can serve any request. This is what makes
  decision 3.7 work without sticky sessions.
- **Amazon RDS (PostgreSQL).** Holds the canonical record of every
  case, every batch, every user, and every change. Every KPI on every
  page comes from a SQL query against this database — there is no
  duplicate store and no derived dataset to keep in sync.
- **Amazon S3 (Uploads).** Holds the raw uploaded files. This is the
  artifact that satisfies the "reproducible after the fact"
  requirement of UC-4: if anyone questions a number on a dashboard,
  the original file is still available, byte-for-byte, in S3.
- **Amazon CloudWatch.** Captures every log line the application
  emits and the standard EC2 / ALB / RDS metrics. This is what makes
  decision 3.9 a one-line operational policy: *if it is not in
  CloudWatch, it does not exist.*

## 5. Low-Level Design

The Low-Level Design refines the same components with their network
placement and access posture. No new component is introduced.

<!-- diagram:lld -->

### Network posture

- **AWS Cloud → Region → VPC.** All AWS resources live inside a
  single VPC in a single region. No cross-region traffic.
- **Public Subnet.** Hosts only the Application Load Balancer. The
  ALB is the single resource with a public-facing listener.
- **Private Subnet.** Hosts the EC2 instances that run the
  application and the RDS database. Nothing in the private subnet has
  a route to the internet for inbound traffic; outbound traffic to
  AWS service endpoints (S3, CloudWatch) goes via the regional
  endpoint, not over the public internet.
- **Regional services outside the VPC.** Amazon S3 and Amazon
  CloudWatch are regional services. They are reached from inside the
  VPC over the AWS network using the IAM role of the EC2 instance —
  no application-layer secret is required.

### Access posture

- **Operator → ALB.** HTTPS on port 443. The ALB enforces TLS.
- **ALB → EC2.** HTTP on the application port. Source-restricted by
  security group: only the ALB's security group is allowed in.
- **EC2 → RDS.** TCP on the PostgreSQL port. Source-restricted by
  security group: only the EC2 instances' security group is allowed in.
- **EC2 → S3 / CloudWatch.** AWS SDK calls authenticated by the
  instance's IAM role. No long-lived AWS access key lives on the box.

## 6. Data Model (Logical)

The application stores eight kinds of records. Identifiers are
generic; service-specific column names are not exposed here because
they are an implementation concern, not a design concern.

| Entity | Purpose |
|---|---|
| **User** | A person who can sign in. Carries display name, role (auditor / manager / skip-manager / admin), and the manager-of-record relationship that defines a manager's "span". |
| **Upload** | A single batch the manager uploaded. Carries who uploaded, when, the file's content type and row count, and an `is_active` flag so superseded batches can be retained without affecting KPIs. |
| **Case** | A revert case. Identified by the natural composite key (address, audit date, auditor). Holds the audit verdict, the appeal verdict, and any post-appeal final judgement. |
| **CaseLifecycle** | The current phase of a case (e.g., awaiting auditor action, awaiting manager review, closed). One-to-one with Case. |
| **CaseVersionHistory** | Append-only record of every change to a Case, with the field name, old value, new value, who made the change, and when. UC-4 reads from this table. |
| **AuditorManagerHistory** | Append-only record of which auditor reported to which manager when. Allows historical KPIs to use the manager-of-record on the day of the audit, not today's reporting line. |
| **Holiday** | Working-day calendar. Used to exclude non-working days from rolling windows. |
| **AccessLog** | Append-only record of sensitive operator actions (uploads, role changes, data deletions). |

## 7. KPI Computation Pipeline

This section describes how the product's central promise — "every
quality indicator one click away, always current" — is fulfilled.

### Inputs
- The set of `Upload` rows where `is_active = true`.
- All `Case` rows attributed to those uploads.
- The `Holiday` calendar.
- The `User` and `AuditorManagerHistory` tables for span resolution.

### Computation
On every page request that needs a KPI, the application:

1. Resolves the **scope** of the request (an auditor's own cases, or
   a manager's span based on `AuditorManagerHistory` as of each case's
   audit date).
2. Resolves the **time window** (rolling 1 / 7 / 30 working days,
   excluding holidays).
3. Groups the in-scope cases by audit date.
4. Derives the metrics:
   - **Pre-Appeal Quality.** `(Cases Audited − Pre-Appeal Incorrect) ÷ Cases Audited × 100`.
   - **Post-Appeal Quality.** Same denominator; numerator credits cases whose appeal was upheld.
   - **Volume Trend.** Case count per day in the window.
   - **Reason Distribution.** `qc2_reason` normalised to a small canonical bucket set, charted as a stacked bar.
5. Returns the data to the page in a single JSON payload.

### Output guarantees
- Two different operators viewing the same scope see the same numbers
  (single source of truth).
- A manager and an auditor viewing the same auditor see numbers
  derived from the same rows; only the chrome around the data
  differs.
- A KPI changes the moment a new batch is activated; no cache step
  delays the change.

## 8. Security & Access Control

- **Authentication.** Every route requires a signed-in session. The
  signed-in user maps to a `User` row, which carries a single role.
- **Authorisation.** Role gates which routes a user can reach and
  which scope (own cases vs. span vs. all) the KPI pipeline applies.
- **Role escalation.** Only an admin can change another user's role.
  Every change is appended to `AccessLog`.
- **Network.** The application is reachable only via the ALB's
  hostname over HTTPS. RDS, S3, and CloudWatch are reachable only
  from inside the VPC using the EC2 instance's IAM role.
- **Data at rest.** RDS storage and the S3 bucket are encrypted using
  AWS-managed keys. The S3 bucket has versioning enabled so that an
  accidental overwrite does not destroy the original file.
- **Data in transit.** Operator ↔ ALB is TLS. ALB ↔ EC2 is inside
  the VPC. EC2 ↔ RDS is inside the VPC. EC2 ↔ S3 / CloudWatch uses
  AWS SDK over the regional endpoint.

## 9. Operations

- **Deployment.** A new application version is rolled out one EC2
  instance at a time. The ALB drains in-flight requests from the
  instance being replaced, then routes only to the healthy peer until
  the replacement is in service.
- **Backups.** RDS automated backups are retained for the standard
  window. The S3 bucket retains its versions per its lifecycle
  policy. No backup procedure needs to be operated by the team.
- **Monitoring.** CloudWatch alarms fire on:
  - HTTP 5xx rate above threshold at the ALB.
  - RDS free storage below threshold.
  - EC2 instance failing health check.
- **Log retention.** Application logs are retained for 30 days in
  CloudWatch Logs. Anything needed beyond that window is exported on
  demand.
- **Capacity.** The architecture scales by adding EC2 instances
  behind the ALB. No code change is required to do so.

---

_This document is end-to-end aligned with the AWS Well-Architected
Framework and the AWS Architecture Center documentation conventions.
Every component shown in the diagrams is referenced in §3
(Architectural Decisions) with the use case it serves and the
tradeoff accepted; every entity in §6 is referenced from a use case
or a decision; every operational guarantee in §9 maps back to a
decision in §3._
