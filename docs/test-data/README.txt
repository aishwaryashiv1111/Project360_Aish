Project 360 test data pack (all values invented)
=================================================
Use with the manual test plan. Files are numbered in the order to use them.
00 and 02 are lists to type in by hand (Admin -> Employees, Admin -> Client names); there is no upload for them.
"valid" files should load; "bad_rows" files load some rows and report the rest; "wrong_header" and similar files must be refused whole.
Two files reproduce known issues and change data on purpose; use them last:
  07_ctr_hours_invoiced_month.csv  (hours accepted into an invoiced month)
  11_ledger_month_13.csv           (ledger month 2026-13 accepted)
Never add real client, employee or invoice data to these files.
