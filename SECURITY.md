# Security policy

## Supported versions

Only the `main` branch is supported. Fixes are made on a branch from `main` and released from `main`.

## Reporting a vulnerability

Report it privately, inside Sandhata. Do **not** open a public issue, post it in a team channel or include
secrets, client data or employee data in the report.

1. Email the code owner (see `.github/CODEOWNERS`) and the Hyperautomation AI COE with the subject
   "Project 360 security", or open a private **security advisory** on this repository
   (Security → Advisories → Report a vulnerability) if that is enabled.
2. Say what is affected (page, API endpoint, file), how to reproduce it with the demo data, and what an
   attacker could do with it.
3. If a secret (key, token, password) may have been exposed, say so at once: it is rotated first, before any
   code fix.

We acknowledge a report within two working days, agree a severity, and fix Critical and High findings before
the next release. The reporter is told when the fix is merged.

## What the pipeline checks

Every pull request runs the company VibeChecker pipeline (`.github/workflows/ci.yml`) and the security scan
(`.github/workflows/security-scan.yml`: pip-audit, npm audit, gitleaks, Trivy). Dependabot opens weekly update
pull requests for Python, npm, Docker base images and GitHub Actions.

A finding you believe is a false positive: ask the Hyperautomation AI COE for a waiver; do not edit around the rule.
