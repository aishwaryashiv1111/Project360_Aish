# Review guidance for Project 360

Flag, in this order:

1. Money and billing errors: wrong totals, VAT, rounding (all money goes through `r2()`), currency mixed up,
   an invoice that could be raised twice, a milestone cap not applied.
2. Access control: an endpoint without the right `require(...)` roles, or data a role should not see
   (day costs, P&L and receivables are finance and management only).
3. Data safety: a destructive database change (rename, drop, type change), real client or employee data,
   secrets or tokens in code, tests or fixtures.
4. Zoho CRM being edited from Project 360: deals, accounts and contacts are read-only here.
5. Integrations that no longer work in mock mode, so tests or Codespaces would need credentials.
6. Acceptance criteria in the linked issue that no test covers.

Do not comment on formatting or naming unless it hides a bug.
