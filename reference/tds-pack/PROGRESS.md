# TDS / TCS module: progress

Read `PROMPT.txt` first, then this file. It says what is built, how it was tested, what was decided, and what is open.
"CA to confirm" means that a Chartered Accountant has to look at it before real returns are filed.

| Stage | What | State |
|---|---|---|
| 0T | Code read, database | Done |
| 1T | Rates, limits, due dates as data | Done, all rows still to be confirmed by a CA |
| 2T | The four main screens | Done |
| 3T | Salary return (24Q / 138) | Done |
| 4T | Checks, interest, late fee, error list | Done. Whole test suite with it: 1,443 passed (27-12-2026). 0T to 4T installed on the office PC the same day, client data unchanged |
| 5T | Imports | Done. Whole test suite with it: 1,485 passed (27-12-2026). Installed on the office PC the same day, client data unchanged |
| 6T to 11T | | Not begun |

## Where the code is

- Server: `backend/apps/tds/`. Screens: `frontend/src/pages/Tds*.tsx`, `frontend/src/components/Tds*.tsx`, `frontend/src/tdsApi.ts`.
- Tests: `backend/tests/test_tds_stage0.py` to `test_tds_stage4.py`, helpers in `tests/tdskit.py`.
- Official file formats: `reference/tds-pack/formats/` (downloaded from Protean on 27-12-2026).

## Stage 0T

### 2.1 What was there and what was missing

| Needed here | In the code before | Where |
|---|---|---|
| Client record, all years in one | Exists | `apps/core/models.py` (`Client`) |
| Salary and tax engine | Exists | `apps/computation`, `apps/salary`, `apps/taxrules` |
| Rule tables with dates, "CA to confirm" | Partly: the pattern of `gst_rate_param`; the TDS tables were missing | `apps/gst/rules.py` -> `apps/tds/law.py` |
| Change log | Exists | `core.AuditLog`, `BaseModel` |
| Maker-checker review | Exists | `apps/practice`, `apps/gst/lifecycle.py` |
| Settings by firm, client, return | Exists | `apps/practice/settings.py` |
| Import staging | Exists for income tax and GST | `apps/imports/staging.py`, `apps/gst/intake` |
| Password vault with a log of each use | Exists | `apps/portal/vault.py`, `apps/gst/vault.py` |
| Requests that take time at a portal | Exists | `portal.PendingRequest`, `gst.GstPortalRequest` |
| Due dates, tasks | Exists for GST | `apps/gst/tasks.py`, `apps/practice/pipeline.py` |
| Editable table for the browser | Exists | `components/GstGrid.tsx`, extended, not copied |
| Reports to read, print, Excel, Word | Exists | `apps/gst/paper.py`, `paper_files.py` |
| Permissions by task | Missing (only roles) | `apps/tds/rights.py`, table `TdsRight` |
| TAN, deductor, deductee, challan, deduction, certificates | Missing | `apps/tds/models.py` |
| Books or trial balance of a client | **Not in the product** | so 7.4 (from the client's books) is left out |
| DSC signing, sending email to deductees | Not in the product | see Stage 8T |

### Built

- Tables of 2.3; the rules of 2.4 in the database: a filed return and its deductions are locked by triggers in PostgreSQL, so no other road (admin, API, script) changes them either.
- The day of payment or credit, whichever is earlier, decides the Act. Form numbers, section names, payment codes and labels are rows (`TdsLaw`, `TdsForm`, `TdsCode`).
- Migrations: `core.0008_client_employee_of`, `tds.0001` to `tds.0004`. None changes or deletes existing client data.

## Stage 1T

- 148 rates, 38 due dates, 1,144 official codes. Screen "Rates and dates" for the firm admin: see, change for the own firm, confirm.
- The order of 3.7 decides the rate, and the reason stands beside it.
- All tests of 3.9 pass.

## Stage 2T

- Deductor, Deductees, Challans, Deductions; paste from Excel in each; keyboard; warnings of 4.5; joining two records of one person.
- All tests of 4.6 pass. 500 pasted rows are saved in about 6 seconds.

## Stage 3T

- The salary of an employee is a computation of the same engine as an income tax return, so the two cannot differ. All 84 salary cases that exist in the test suite were run through both roads with the same total income and tax.
- "Fill from income tax computation" and the way back need a recorded consent.
- Tax Year 2026-27: slabs, rebate and standard deduction are not loaded. Quarter 4 says "Not loaded" and does not calculate.

## Stage 4T

- **Check** tab: tax deducted against tax due, challans against their deductions, PANs, interest and late fee. It works itself out again with each change. Fixes: correct the tax, another challan, open the row or the person, use the bank's value. Reports to print, Excel, Word, and saved versions with name and date.
- **Interest** by two counts side by side. What is to pay goes by the department's count; a firm can change that under Rates and dates (`interest_by_calendar_month`). The challan row says what interest is due on it.
- **PAN check** by hand, by result file, or through a licensed service (off until its address and key are set in `.env`; nothing is sent until then). Two answers: is it valid, and whose is it.
- **Challan check** with receipts (PDF) or a list of payments (Excel, CSV). The field that differs is named.
- **Error list** at the foot of every screen of the return. It stays open; a click opens the exact cell. Errors have to be corrected. A warning can stay with a reason and a name; when its text changes, it asks again.
- Tests: all figures of 6.7 are in `test_tds_stage4.py` and pass. The row "Faijas M I" of the video is not used, as the prompt says.

## Stage 5T

- One road for every import: upload, look through, save. Nothing is written before "Save" is pressed. Each row says add, change, same, error or skip, with counts and totals. The last import can be undone, as long as nothing was changed after it.
- **Excel** (.xlsx, no macros): blank format, format with my data, data only (quarter or year). ADD, or REPLACE ALL, which says how many rows go and has Cancel as the default. The file comes back with wrong cells in red and a column of reasons. Own Excel files: columns are matched once and remembered for the client. For Quarter 4 also the salary sheets.
- **Old return files** (.txt, .fvu, .tds, also inside a ZIP with a password the user types): TAN, form, year and quarter come from the file; a file of another TAN is refused. The section of a challan is filled from its deductions. Many files at once run in the background and can create the missing TANs.
- **Challans**: receipts (PDF) and lists of payments. Matched by BSR, date and serial number; other years are left out with the reason.
- The layouts of all 18 official formats are rows (`TdsLayout`, from `official/layouts.json`), used for reading here and for writing in 6T.
- Tests: `test_tds_stage5.py`, `test_tds_stage5_salary.py`; the four published samples of Protean are read and compared (`tests/tds_samples/`). Export and import again gives no change; a bad row saves nothing from that row and names the cell; another TAN is refused. In the browser: four scripts (Excel, own Excel, return file with undo, many files).
- Found and corrected on the way: the year of an old-law challan was taken from the wrong day (`law.challan_day`); two sheets with nearly the same name ("Deduction", "Deductions") were both read as TDS rows, so the Chapter VI-A sheet is now called "Deductions from income"; the list did not refresh after a cell was corrected.
- 7.4 (from the client's books) is **left out**: CA Mitra has no books module.

### Not tried with real files

| What | Why | What is needed |
|---|---|---|
| Result file of the PAN check | No public description of the file was found. The reader goes by the headings and words in it | One real file |
| Challan receipt (PDF) | Written from the known wording of the receipt | One real receipt |
| CSI file | The layout is not published. The file is refused with a message | One real file, or the layout |
| Consolidated file (.tds) of TRACES | Its layout is published nowhere. It is read by the positions of the regular format; a line that does not fit is refused, not guessed at | One real file with its password |
| PAN service | No contract yet | Name and papers of the provider |

## Decisions (tell me if one should be different)

1. Code 1011 is, in the official list, the joint development agreement (table 3(ii)), not the purchase of property as the prompt has it. Property is reported in Form 141 only, so its code stays empty.
2. Codes 1004, 1011, 1012, 1014 to 1018, 1066, 1071, 1072, 1090 to 1092 have the official code but **no rate**. The user types the rate.
3. Rates of FY 2025-26 come from published charts. The government's page refused the download. All are "CA to confirm".
4. 194EE and 194G are not in the official list for 27Q, so they are offered in 26Q only.
5. TCS without PAN: twice the rate, at least 5%, at most 20%. TCS late payment: 1% a month up to 31-03-2025, 1.5% after that. TCS of March is due on 7 April. CA to confirm.
6. Government deductors: the day of deposit is empty, as the prompt says. Until it is entered no interest for late payment is worked out for them, and the screen says so.
7. The yearly limit counts for one payer and one payee over all TANs and forms of the client.
8. A typed rate needs a reason code. A typed tax is allowed; the check then shows the difference.
9. A certificate that covers only a part of a payment: one row with the mixed rate, and a button "Split into two rows", because the return file wants one row for each rate.
10. An over-used challan is a warning, not an error: the official format has no such rule.
11. When a PAN turns out to be invalid, the tax that was deducted stays as it is, and the check shows the shortfall. It is never changed by itself.
12. A late fee is worked out for the regular return only.
13. TDS from a superannuation fund is not counted in the shortfall on the screen, although the total in the official file includes it. CA to confirm.
14. The rule that the old regime cannot be chosen after the due date binds a person's own return, not the employer's salary record.
15. The limits of validation in the income tax module that matter only for filing an ITR do not stop an employee's record. They are not repeated in the TDS error list either.
16. TAN and PAN are masked in reports and lists too. Showing one is logged.
