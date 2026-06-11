# RDR Dashboard — System Design

## 1. Overview

The RDR Dashboard is an internal web application for RDR team. Managers and leadership upload revert
case files in batches as part of their daily workflow; the application
recognises unique cases, persists them, and continuously updates a set
of role-aware quality KPIs. Auditors and managers can sign in at any
time and immediately see the metrics that matter to them — there is no
ad-hoc querying, no on-demand report generation, and no chase emails to
keep leadership informed.

The system is designed around a single guiding principle: **every
quality indicator a leader or auditor would otherwise have to ask for
should be one click away, and always current.** 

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

## 3. Architecture

### 3.1 Single web application, role-aware UI
- One Flask web application with role-based views
  (auditor, manager, skip-manager), served from a single URL.
- Require zero-friction "sign in and see"
  access for two distinct audiences. A single application keeps the
  authoritative copy of every case and every KPI, so an auditor's view
  and their manager's view are guaranteed to agree.

### 3.2 Batch upload, recompute on read
- Files are uploaded as discrete batches by the manager.
  KPIs are not precomputed; they are derived on every page request
  from the union of all active batches.

### 3.3 Unique-case recognition at ingest
- A case is identified by the natural composite key
  (address identifier, audit date, auditor). 
- We carry a version history table.

### 3.4 Relational store
- Amazon RDS for PostgreSQL.
- The dataset is highly relational (cases reference uploads,
  auditors reference managers) and the
  KPI queries are aggregate SQL — counts, ratios, time bucketing.
  PostgreSQL's window functions and date arithmetic let us express
  the rolling daily metrics directly in SQL, which keeps the
  application code thin. Choosing the managed RDS service means we do
  not own backups, patching, or failover.
- The team's write
  volume (one batch per day, on the order of thousands of rows) is
  far below what a single RDS instance handles, so this is not a
  practical limit.

### 3.5 Object storage for raw uploads
- Amazon S3 stores the raw uploaded file alongside the
  parsed rows in the database.
- We require the original artifact to remain available for
  audit. S3 is the AWS-standard durable object store; it gives us
  versioning, server-side encryption, and lifecycle management out of
  the box. Keeping the raw file separately from the parsed rows means
  we can re-parse a batch if the parsing logic is ever corrected.
- Two storage tiers (S3 + RDS) instead of one. The
  separation is worth it because the access patterns — bulk write of
  a binary blob versus row-level reads/writes — are fundamentally
  different.

### 3.9 Centralised observability
- Amazon CloudWatch collects application logs and the
  EC2 / ALB / RDS service metrics.
- We plan such that leadership should not have to chase information.
  The same expectation applies to operations: when a page is slow or
  a batch fails, the on-call engineer must be able to answer "what
  happened" in one place. CloudWatch is the AWS-native answer that
  ships with the services we already use, so it integrates without
  custom agents.

## 4. High-Level Design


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
- **Amazon RDS (PostgreSQL).** Holds the canonical record of every
  case, every batch, every user, and every change. Every KPI on every
  page comes from a SQL query against this database — there is no
  duplicate store and no derived dataset to keep in sync.
- **Amazon S3 (Uploads).** Holds the raw uploaded files. This is the
  artifact that satisfies the "reproducible after the fact"
  requirement of UC-4: if anyone questions a number on a dashboard,
  the original file is still available, byte-for-byte, in S3.
- **Amazon CloudWatch.** Captures every log line the application
  emits and the standard EC2 / ALB / RDS metrics.

## 5. Low-Level Design

<!-- diagram:lld -->

### Network posture

- **AWS Cloud → Region → VPC.** All AWS resources live inside a
  single VPC in a single region. No cross-region traffic.
- **Public Subnet.** Hosts only the Application Load Balancer. The
  ALB is the single resource with a public-facing listener.
- **Private Subnet.** Hosts the EC2 instance that runs the
  application and the RDS database. Nothing in the private subnet has
  a route to the internet for inbound traffic; outbound traffic to
  AWS service endpoints (S3, CloudWatch) goes via the regional
  endpoint, not over the public internet.

## 6. Data Model (Logical)

The application stores six kinds of records. Identifiers are
generic; service-specific column names are not exposed here because
they are an implementation concern, not a design concern.

| Entity | Purpose |
|---|---|
| **User** | A person who can sign in. Carries display name, role (auditor / manager / skip-manager / admin), and the manager-of-record relationship that defines a manager's "span". |
| **Upload** | A single batch the manager uploaded. Carries who uploaded, when, the file's content type and row count, and an `is_active` flag so superseded batches can be retained without affecting KPIs. |
| **Case** | A revert case. Identified by the natural composite key (address, audit date, auditor). Holds the audit verdict, the appeal verdict, and any post-appeal final judgement. |
| **CaseLifecycle** | The current phase of a case (e.g., awaiting auditor action, awaiting manager review, closed). One-to-one with Case. |
| **AuditorManagerHistory** | Append-only record of which auditor reported to which manager when. Allows historical KPIs to use the manager-of-record on the day of the audit, not today's reporting line. |
| **AccessLog** | Append-only record of sensitive operator actions (uploads, role changes, data deletions). |

## 7. KPI Computation Pipeline

This section describes how the product's central promise — "every
quality indicator one click away, always current" — is fulfilled.

### Inputs
- The set of `Upload` rows where `is_active = true`.
- All `Case` rows attributed to those uploads.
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
- **Network.** The application is reachable only via the ALB's
  hostname over HTTPS. RDS, S3, and CloudWatch are reachable only
  from inside the VPC using the EC2 instance's IAM role.
- **Data at rest.** RDS storage and the S3 bucket are encrypted using
  AWS-managed keys. The S3 bucket has versioning enabled so that an
  accidental overwrite does not destroy the original file.