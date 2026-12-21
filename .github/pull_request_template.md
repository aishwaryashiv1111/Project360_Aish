Linked issue: #

## What does this change?

## Acceptance criteria and their tests

| Criterion | Test |
| --- | --- |
|  |  |

## How was it tested?
- [ ] New/changed behaviour has automated tests
- [ ] Ran the checks locally (see README): `cd backend && ruff check . && python -m pytest -q`;
      `cd frontend && npm run lint && npm run typecheck && npm test && npm run build`

## How to test (for testers, with demo data)

Steps for the tester, using the demo data (`bash scripts/start-dev.sh` in a Codespace on this branch, or
`docker compose up --build` on the team test machine):

1.

- [ ] Tester: ran the steps above and each acceptance criterion by hand, and approved this pull request.
      Bugs found are raised with the Bug template and linked here.

## Safety checklist
- [ ] No secrets, keys or passwords in the code or config
- [ ] New endpoints require sign-in and check the user may access the data
- [ ] New dependencies are real, maintained packages with pinned versions
- [ ] Personal data: none added / handled as agreed with the COE
- [ ] No real client data or real employee data (anonymised samples only)
- [ ] Database changes are additive only (or agreed with the developer)
- [ ] Shared files (models, seed, config, main, App.jsx, api.js, ui.jsx) changed only if needed, and said so above

The VibeChecker pipeline comments its results on this pull request.
