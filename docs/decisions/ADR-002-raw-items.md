# ADR-002: One raw table with a JSON payload

Status: Accepted, Dec 27, 2026

## Context
Items will come from Notion, newsletters and pasted text, with different fields. They must be kept as they arrived, and a rerun must not duplicate them.

## Decision
One table, `raw_items`, holds each arrival in a `jsonb` column and is never edited. A unique rule on source, source item id and a SHA-256 of the payload makes loading safe to repeat. Changed content becomes a new row.

## Alternatives
One table per source: a new source would need a migration, and the fields are not known yet. Checking for duplicates in code: a bug or two overlapping runs could still write one.

## Consequences
Later steps must read fields out of JSON and pick the newest row per item. `jsonb` keeps the values, not the key order or spacing of the original.
