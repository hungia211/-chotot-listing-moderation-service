# Assumptions

This document records the behavioral decisions made where `BRIEF.md` and
`openapi.yaml` are incomplete or contradictory. Storage, worker retry, and the
concrete concurrency-control mechanisms will be finalized during Sprint 2
(System Design); the invariants stated here are requirements for that design.

## A1 — Asynchronous submission for trusted sellers

**Ambiguity:** The brief says every new submission returns `202` with status
`pending` and is not evaluated inline, while R4 says trusted sellers are
published immediately.

**Decision:** Every valid new submission returns `202` with status `pending`.
Trusted-seller handling runs asynchronously and publishes at the first worker
attempt after the mandatory R1 and R3 checks and the verification gate.

**Rationale:** This preserves one submission path, follows the explicit
asynchronous API behavior, and keeps retries and concurrent processing
consistent. “Immediately” means without R2 review once the worker processes the
listing.

**Cost of being wrong:** If R4 was intended to publish inside the HTTP request,
trusted listings will have a short period in `pending` before publication.

## A2 — Banned keywords override trusted-seller bypass

**Ambiguity:** R1 says a banned-keyword match is always rejected, while R4 says
trusted sellers bypass moderation entirely.

**Decision:** R1 has the highest precedence for every seller. A trusted listing
that matches R1 is rejected. If R1 and R3 both trigger, R1 determines the
outcome, although both evaluated and triggered rules may be reported.

**Rationale:** The word “always” makes R1 the strongest safety requirement, and
publishing prohibited content has a higher cost than unnecessarily rejecting a
trusted listing.

**Cost of being wrong:** If trust was intended to override every rule, trusted
sellers may have listings rejected when the intended behavior was immediate
publication.

## A3 — Verification is required for trusted bypass

**Ambiguity:** Seller `s-1005` satisfies R4 with a trust score of 88 but also
satisfies R5 because it is unverified.

**Decision:** R4 bypass is available only when `trust_score >= 80` and
`verified = true`. An unverified seller is handled by R5 unless R1 or R3 has
already produced a rejection.

**Rationale:** Verification is treated as an eligibility gate for automatic
publication. This gives R5 meaningful behavior for the conflicting seed record.

**Cost of being wrong:** If trust score was intended to override verification,
high-trust unverified sellers will be sent to human review unnecessarily.

## A4 — Rule precedence and explainability

**Ambiguity:** The brief does not define rule order, the outcome when multiple
rules trigger, or which evaluated rules must appear in `reasons`.

**Decision:** Outcome precedence is R1, R3, R5, R4, R2, then default approval.
R1 and R3 are evaluated for every seller. If neither rejects, R5 is evaluated;
a verified seller with `trust_score >= 80` then triggers R4 and bypasses only
R2. All remaining listings are evaluated by R2. Reasons include exactly the
rules that were actually evaluated and triggered, in precedence order. R1
messages include the matched term as required by the API contract.

**Rationale:** The order is deterministic, keeps banned-content and duplicate
protection universal, preserves the verification gate, and limits R4 bypass to
the price-anomaly rule. It is simple to express as table-driven tests.

**Cost of being wrong:** This narrows the literal “bypasses moderation
entirely” wording of R4. Trusted sellers still pay the cost of R1 and R3 checks
and can be rejected as duplicates.

## A5 — Optional idempotency key and atomic submission

**Ambiguity:** Idempotency is mandatory, but the OpenAPI document does not say
where the key is supplied or how long it is retained.

**Decision:** The service accepts an optional `Idempotency-Key` request header.
With a key, the first request returns `202`; a replay with the same canonical
request returns `200`, the same listing ID, and the listing's current status; a
different request using the same key returns `409`. The key is retained for as
long as its listing is retained. Claiming the key, creating the `pending`
listing, and recording durable moderation work are one atomic operation. When
the header is absent, each request is a new submission, but listing creation and
moderation-work recording are still atomic.

**Rationale:** An optional header supplies the missing transport mechanism
without rejecting clients that follow the current OpenAPI document. Atomic work
recording prevents an accepted listing from being left unprocessed. The exact
storage and transaction mechanism is deferred to Sprint 2.

**Cost of being wrong:** If the key was intended to be mandatory, keyless
retries may create multiple submissions. If the key had a shorter intended
retention period, retaining it with the listing uses additional storage and
prevents earlier reuse.

## A6 — Idempotent replay reports current state

**Ambiguity:** The replay response uses `ListingAccepted`, but the contract does
not say whether its status is the original `pending` value or the current
listing status.

**Decision:** A successful replay returns the original listing ID and its
current status at the time of the replay.

**Rationale:** Current state is more useful to an aggressively retrying client
and remains valid under the response schema.

**Cost of being wrong:** A client expecting the original acknowledgement may
observe a later status such as `published` or `rejected` instead of `pending`.

## A7 — Exact duplicates and active claims

**Ambiguity:** R3 does not define “the same,” which statuses are active, or how
concurrent duplicate candidates are resolved.

**Decision:** Two listings are equal only when their structured `seller_id`,
`category_id`, `price_vnd`, `title`, and `description` values are exactly equal.
The duplicate fingerprint is derived from a deterministic typed structure, not
ambiguous string concatenation. Active listings are `needs_human`,
`auto_approved` if materialized, and `published`; `pending`, rejected, and
expired listings are not active. R3 applies to every seller, including trusted
sellers. Duplicate checking, claiming an available fingerprint, and committing
the moderation decision are atomic. A listing is excluded from matching its own
claim. Retries may reuse a claim owned by the same listing, while stale attempts
may not acquire, overwrite, or release another listing's claim.

**Rationale:** Exact comparison is deterministic and testable. An atomic,
owner-aware claim ensures that concurrent workers cannot both make identical
listings active. Concrete locking, versioning, and storage choices are deferred
to Sprint 2.

**Cost of being wrong:** Cosmetic text changes can evade exact duplicate
detection. Treating `needs_human` as active may reject a later submission even
if the first listing is eventually rejected by a moderator.

## A8 — Banned-term word boundaries

**Ambiguity:** R1 does not define Unicode word boundaries or multi-word matching.

**Decision:** Match case-insensitively after NFC normalization, using non-letter or non-digit boundaries and the seed term's exact internal characters.

**Rationale:** This is deterministic and avoids fuzzy text classification.

**Cost of being wrong:** Accent or whitespace variants may not match.

## A9 — Automated approval and publication

**Ambiguity:** The lifecycle does not say whether `auto_approved` must be observable before `published`.

**Decision:** Commit automated approval and publication together, allowing `pending` to transition directly to `published` with an `approved` decision.

**Rationale:** A separate local transition adds failure states without required behavior.

**Cost of being wrong:** Consumers expecting to observe `auto_approved` will not see it.

## A10 — Expiration is not automated

**Ambiguity:** `expired` is defined without a TTL, scheduler, or transition trigger.

**Decision:** Keep `expired` in the API model, but exclude automatic expiration and scheduling.

**Rationale:** Implementing expiry would require an invented policy.

**Cost of being wrong:** Published listings may remain published when expiry was expected.
