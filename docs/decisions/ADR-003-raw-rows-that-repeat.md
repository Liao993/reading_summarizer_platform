# ADR-003: A raw row whenever the newest one differs

Status: Accepted, Dec 27, 2026. Replaces the unique rule in ADR-002.

## Context
ADR-002 allowed one row per item and content. Text that changed from A to B and back to A added no third row, so the newest row showed B. Items are now built from the newest row.

## Decision
A row is added when its hash differs from the hash of the newest row of the same item. A lock in the database lets one load run at a time. The signature on a link to an uploaded Notion file changes at every read, so it is left out of the hash.

## Alternatives
Keep the unique rule and add a "last seen" column: raw rows would no longer be write-once, and the job login would need to update them.

## Consequences
The database no longer refuses a duplicate by itself, so every write must go through `load`. The release before this one cannot load into the new table, because it relies on the removed rule.
