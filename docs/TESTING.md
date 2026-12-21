# Testing a pull request (for testers)

You do not need Claude for this, only a GitHub account with access to the repo.

1. Open the pull request. Read the story's acceptance criteria and the "How to test it" steps.
2. Click **Code > Codespaces > Create codespace on <branch>**. When it opens, run `bash scripts/start-dev.sh`.
   Open the forwarded port 5173 to see the app with demo data. Sign in with the demo users in the README; the password is in `.demo-password` at the top of the repository (created on first start), or your own `DEMO_PASSWORD`.
3. Run the steps and check each acceptance criterion. Also try one thing the steps do not cover
   (a wrong file, an empty field, a large number, another role).
4. If something fails, raise it with **New issue > Bug**, link the pull request, attach the anonymised sample
   file you used, and comment on the pull request with the bug number. Choose **Request changes**.
5. If everything passes, tick "Tested by" in the pull request description and choose **Approve**.
6. Stop the Codespace when you finish (Codespaces > ... > Stop) so it does not use the free hours.

Rules: only demo data or anonymised samples, never real client or employee data. Money figures must match to the
penny; a wrong amount is always a Blocker.

Keep your manual test cases in the story issue as a comment titled "Test cases", one line per acceptance
criterion, so they can be re-run before each release.
