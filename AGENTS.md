# Rules for AI coding assistants (and humans)

This repository follows the company's **vibe-coding standard**. Every push and pull request runs the shared
VibeChecker pipeline (code review + build & tests). Code that breaks these rules is blocked, so follow them
while generating code.

## Repository layout
- `frontend/`: web app (Next.js + TypeScript). Use for UI.
- `backend/`: APIs and AI agents (Python + FastAPI). Put business logic, database access and AI calls here.
- `workflow/`: approval and process flows (Flowable 7, BPMN, Java 17 / Spring Boot).
Keep each part in its own folder with its own dependencies and tests. Do not add other languages or
frameworks without agreement from the Hyperautomation AI COE.

## Never
- Never put secrets (API keys, passwords, tokens, connection strings) in code, config files, tests or
  examples. Read them from environment variables; list the names in `.env.example` with empty values.
- Never commit `.env` files, credentials, private keys, database dumps or real personal data.
- Never send an AI provider / Stripe / database key to the browser. Call those from the server only.
- Never build SQL, shell commands, file paths or URLs by concatenating user input.
- Never disable TLS verification, CSRF protection or authentication "temporarily".
- Never use `eval`, `exec`, `pickle` or similar on data from users.
- Never add a dependency you have not verified exists on the official registry (npm / PyPI / Maven Central),
  and never use `*`, `latest` or unpinned versions.

## Always
- Every endpoint requires authentication unless it is explicitly public (health checks). Check that the
  signed-in user may access the specific record (no IDOR), on the server, not only in the UI.
- Validate all input with a schema (zod / pydantic / Bean Validation) and return generic error messages.
- Write tests for every new endpoint, process or business rule. The pipeline fails without passing tests
  and enforces minimum coverage.
- Keep the lockfile committed and up to date.
- Log useful events, but never passwords, tokens or personal data.

## Before you open a pull request
Run the checks listed in the README of each folder you changed ("Run the checks locally"). Fix every Critical/High finding. If a finding
is a false positive, ask the Hyperautomation AI COE for a waiver (they add it to the central policy);
do not edit around the rule.
