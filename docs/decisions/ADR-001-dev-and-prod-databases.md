# ADR-001: Docker Postgres for development, Neon for production only

Status: Accepted, Dec 27, 2026

## Context
Development must never touch real articles or a real password. The free plan and the owner's time favor setting up as little as possible.

## Decision
Development uses a throwaway Postgres in Docker, filled with invented articles. Only production uses Neon.

## Alternatives
A second Neon project for development. Rejected: it adds a password to look after, and the cloud build session cannot reach Neon.

## Consequences
We cannot test on the exact Neon setup before a release. We would revisit this if a release failed because Neon behaves differently from Docker.
