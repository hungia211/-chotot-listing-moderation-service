# AI Notes

## Division of Work

I used ChatGPT for requirement analysis, ambiguity resolution, architecture review, task planning, and reviewing implementation reports. Codex was primarily responsible for code implementation, database migrations, automated tests, and debugging.

I made the final technology and business-rule decisions, directed the implementation tasks, managed Git commits, and manually verified API behavior through Swagger UI and PostgreSQL queries.

My approach was to delegate implementation and repetitive verification to AI while retaining responsibility for requirements, design decisions, and acceptance testing.

## Where AI Was Wrong

An early moderation design allowed trusted sellers to bypass duplicate detection. During the design review, we identified that this conflicted with the duplicate-rejection requirement. I directed the design to evaluate R1 and R3 before applying the trusted-seller exemption.

Another generated API route used `{listing_id}` instead of the required OpenAPI placeholder `{id}`. An automated contract assertion exposed this mismatch, which was corrected before delivery.

## Abandoned Approaches

The initial trusted-seller bypass design was abandoned during the architecture review, before implementation, because it could allow duplicate active listings.

Redis and Celery were also considered but not adopted. PostgreSQL already provided durable storage, transactional job creation, and concurrency controls, making a separate message broker unnecessary for this assignment.

I did not record the exact time spent evaluating these alternatives.

## Lessons Learned

AI accelerated implementation, but generated solutions still required explicit business invariants, contract verification, and concurrency testing. Passing tests alone did not replace understanding the system's behavior and architectural trade-offs.
