# Client and finance templates

Three workbooks are produced today by exporting from Zoho Analytics and adding manual columns. Project 360 now holds
those manual columns and produces each workbook in the same layout. The same datasets are pushed to Zoho Analytics
(`sow_tracker`, `timesheet_pack`, `invoice_register`).

| Template | Where in Project 360 | API |
|---|---|---|
| Invoice register (`Invoice_tracker_360.xlsx`) | Invoicing → **Invoice register** | `GET /api/exports/invoice-register.xlsx?date_from&date_to&entity&drafts` |
| SOW tracker (`SOW_Tracker_360.xlsx`) | SOWs → **Download SOW tracker** | `GET /api/exports/sow-tracker.xlsx?account_id` |
| Client timesheet pack (`Vodafone_Sandhata_TRE - Nov26.xlsx`) | SOW → Client SOW tracker → **Download pack** | `GET /api/exports/timesheet-pack.xlsx?sow_id&month=YYYY-MM` |

## 1. Invoice register

| Column | Source in Project 360 |
|---|---|
| BU ID | Account → Billing settings → Finance BU ID (e.g. BU022) |
| Invoice Number | Client numbering on the account or bill-to company, e.g. `{prefix}{yyyy}{mm}{dd}{seq:2}` → VF2026113001; sent to Books / Xero as the invoice number. Empty format = Books / Xero numbering |
| Company Name | Bill-to company on the SOW (e.g. Vodafone Ltd, Vodafone Procurement Company S.a r.l.), else the account name |
| Invoice Date | Issue date (set when submitted) |
| Inv From / Inv To | Service period: the month invoiced, editable on a draft |
| Rate / Days/Hrs | From the invoice lines: total days, and the rate when all lines share one |
| Net / VAT / Gross | Subtotal, tax, total. VAT follows the bill-to company's treatment (standard, zero rated, reverse charge, exempt) |
| Paid Amount / Paid Date | Synced hourly from Zoho Books / Xero |
| Comments | Register comment: defaults to the PO number, else the SOW client ref; editable (e.g. "MSG SOW 1", "Cherishma Nov 26") |
| PO Number | The received PO, else the comment |
| Currency *(added)* | Invoice currency: the template mixes GBP and USD invoices without saying which |
| Portal *(added)* | Where the invoice was submitted: Ariba, Oracle, Fieldglass or Email, from the SOW's procurement route |
| Portal Ref *(added)* | The invoice's reference in that portal (needed for Ariba and Oracle) |

Numbering tokens: `{prefix}` `{yyyy}` `{yy}` `{mm}` `{dd}` (service-period end) `{seq:2}` (nth invoice with the same stem) `{run:5}` (running number).
The template's numbers map to: `VF{yyyy}{mm}{dd}{seq:2}`, `VPC…` (same, prefix on the bill-to company), `Adexo{dd}{mm}{yy}{seq:2}`,
`MSG{dd}{mm}{yyyy}{seq:2}`, `RBS{run:5}`, `AVIVA{yyyy}{mm}{dd}{seq:2}`.

## 2. SOW tracker

| Column | Source |
|---|---|
| SOW | Client division on the SOW (VF-UK, VF-VOIS, VF-GROUP, VF-RICOH, VF-VBIT/DXL …) |
| FY | Worked out from start/end (April–March): `FY 26/27`, or `FY27 to FY31` across years; can be overridden |
| Sandhata Ref | SOW number |
| FF number / RICOH Ref / Bid ID | Client ref (one per line), `N/A` if none |
| SOW Description / Type | Title; Fixed (Fixed Price, Milestone) or T&M |
| Vodafone Manager / VF PO SPOC | Client manager / client PO contact |
| Sandhata SPOC | SPOC user, else the project manager |
| SOW Value (GBP) / (Euro / INR) | Value in GBP (converted with the FX table), and the original value when not GBP |
| Start / End Date | SOW term |
| Sent to Vodafone | Sent-to-client date, else the date the SOW moved to *Sent to Client* |
| FF Raised / Review / Accept / Approval | Fieldglass dates; `N/A` when the procurement route is not Fieldglass |
| Vodafone PO / RICOH PO | Received POs by issuer; RICOH PO is `N/A` unless the route is via an intermediary |
| SOW status | Closed once a PO is received, else Open; can be overridden |
| Status Update | Dated status notes on the SOW, PO chase notes and PO receipt, e.g. "05th Dec - Received PO" |

Tracker fields stay editable after signature (they describe paperwork, not the contract): SOW → Client SOW tracker → Edit tracker fields.

Import (PMO and finance): Statements of work → Import SOW tracker, for one account. Rows match SOWs by Sandhata Ref, else create a SOW on the chosen
project (default: the account's latest open project). Only cells that differ from the current export are written; empty and `N/A` cells change
nothing; description, type, value and dates change only on Draft SOWs. Vodafone PO / RICOH PO numbers create or complete received POs with that issuer.
Status Update lines not yet shown are added as dated status notes. Uploading again changes nothing.
New SOWs are Signed when the row has a PO, an FF approval date or status Closed; a Signed SOW without a PO number gets a PO request
(requested on the FF approval or sent date), as on signature. Imported SOWs whose end date has passed while the project is still active
raise the `sow_expired` exception on the Controls page: raise an extension or close the project. The export shows the newest received PO per issuer.

## 3. Client timesheet pack (Vodafone TRE)

Built from approved Zoho People timesheets for one SOW and month. Each Zoho People job code is mapped (Timesheets &
recon → Job code mapping) to a client work item.

| Column | Source |
|---|---|
| Supplier | Sandhata |
| Name | Employee |
| Project Code / Defect ID / PBI | Work item client code, e.g. STLVF-2003 |
| Budget Group / Description / Additional Comments | Work item |
| Effort in Days | Approved hours ÷ hours per day (8) |
| Rate | Work item day rate, else the person's forecast rate |
| Value | `=Days × Rate` (formula, as in the template) |
| Project Manager / Lead, WBS, CC, AUC, Status | Work item |
| PO | SOW PO number |

Sheets and formulas match the template: **Detailed timesheet** (with totals and *Milestone payable*), **Summary**
(per work item and rate, no names) and **Budget Summary** (`SUMIF` per budget group, total, milestone value, and
`Invoice Value = MIN(timesheet value, milestone value)`).

**Capped T&M billing.** When "Cap each month's T&M invoice at that month's milestone" is set on the SOW, the month-end
invoice is the lower of the timesheet value and that month's milestone (Nov-26: 65 days = £30,120, invoiced £30,012),
the milestone is marked invoiced, and the timesheet lines are kept on the invoice as the breakdown.

**Client confirmation (E09-S07).** On the SOW, under the pack download, mark each month's pack *Sent to client* (date,
recipient; you are the sender), then record the client's reply: *Confirmed* (by whom, date) or *Changes requested*
(comment). A re-issued pack is a new version; only the latest counts. When the account's billing setting *Invoice needs
client confirmation* is on, the month's T&M invoice stays in Draft (no Fieldglass milestone, submission or Books / Xero
posting) until the latest version is Confirmed. Packs still waiting after `CONFIRMATION_DAYS` working days (default 5)
appear in Exceptions.

## 4. Rate card and SOW forecast workbook (E06-S04)

**Rate card** (Admin → Rate card → **Upload rate card**, Finance or PMO; Excel or CSV): Class, Role, Location, Currency,
Day Rate, Valid From, Valid To. A row is matched on class, role and location (spaces at the ends and case ignored),
currency and Valid From, so uploading again updates the day rate and Valid To in place; a new Valid From adds the next
rate period. The file has no day cost: new rows get cost 0 and show *not set* until Finance adds the cost; existing rows
keep theirs. Sample: `docs/samples/Sample_Rate_Card.xlsx` (invented rates).

**Forecast workbook** (SOW → Resource forecast → **Upload forecast**, PMO, Draft SOWs only): the forecast template.
The sheet named after the SOW (number or client ref), or the only sheet with the table, or the one typed in *Sheet*.

| Template | Project 360 |
|---|---|
| Class, Role, Location, FTE | Forecast line class, role, location (UK, India, …) and FTE |
| Month columns (`Apr'26` …) and Mandays | Days per month (the months are used; a different Mandays is reported) |
| Applicable Day Rate / Total Price | Not used: the rate card's rate valid in each month is used (a different rate is reported) |
| Start Date / End Date | Period used to check milestone dates (else the SOW term) |
| Milestone Name, % of payment, Milestone Date | Milestones by name: amount = % × total forecast value (rounding on the last one when they total 100%). A % cell (0.3) or text `30%`; a value above 100% is reported |

Values are the ones Excel saved with the formulas. A line with no saved values is worked out only from the template's
`ROUNDUP(FTE × days used, 0) ± n` when the days used are numbers; otherwise it is skipped: save the workbook in Excel first.
A line with no rate on the rate card is skipped, never guessed. Uploading again replaces the SOW's forecast (people and
teams on lines of the same class, role and location are kept); a Signed SOW needs a new version (extension SOW).
Sample: `docs/samples/Sample_Forecast_Workbook.xlsx` (made-up names): 408 mandays, GBP 160,610 with the sample rate card.
A forecast that differs from the SOW value is reported; the SOW value is not changed. Lines whose rate has no day cost
show *cost not set*: the SOW, Reports and Executive forecast show no forecast margin for them (not a false 100%).
