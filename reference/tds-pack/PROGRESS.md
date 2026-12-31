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
| 6T | Payment sheet, draft, return file, FVU | Done. Whole test suite with it: 1,521 passed (27-12-2026). Installed on the office PC the same day |
| 7T | Filing, status, defaults, corrections | Done. Whole test suite with it: 1,558 passed (28-12-2026). Installed on the office PC the same day |
| 8T | Certificates | Done. Whole test suite with it: 1,589 tests, 1,587 passed at once (28-12-2026). Two failed: GST papers had begun to accept PDF (put right, GST keeps Excel and Word), and one test called the new sending address without ending each request (test put right). Their files and all files that use papers were run again and pass. Installed on the office PC the same day |
| 9T | Form 141 by PAN, TCS | Done. Whole test suite with it: 1,630 tests, all passed (28-12-2026). Installed on this PC on 28-12-2026. |
| 10T | Tax audit report, the firm's view, reminders, tasks, rights, reports | Done. Full suite: 1,674 tests, 1,673 passed in the run and 1 failed (test_tds_stage2 test_c_500_rows_in_one_action took 26.3 s against its limit of 25 s while builds and browser checks ran on the same PC; run again alone it passed 3 times out of 3 in 9 to 11 s, nothing was changed for it). Installed on this PC on 28-12-2026. |
| 11T | Final check | Done. Whole test suite with it: 1,679 tests, all passed (28-12-2026). Installed on this PC on 28-12-2026. |
| 12T | The screens as in Winman | Done. Whole test suite with it: 1,839 tests, all passed (31-12-2026) |

## Where the code is

- Server: `backend/apps/tds/`. Screens: `frontend/src/pages/Tds*.tsx`, `frontend/src/components/Tds*.tsx`, `frontend/src/tdsApi.ts`.
- Tests: `backend/tests/test_tds_stage0.py` to `test_tds_stage11.py`, the browser journey in `tests/browser/`, helpers in `tests/tdskit.py`, `tests/tdsfilekit.py` and `tests/tdscertkit.py`.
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

## Stage 6T

- **Payment sheet** (one TAN, one month; button on the TAN page and on every return): what is due, challan by challan, with a Copy button beside every value and "Open e-Pay Tax" in a new tab. Company payees (major head 0020) and others (0021) apart; one section per challan under the 1961 Act, up to 20 payment codes under the 2025 Act; interest up to today; late fee in the last month of a quarter. A challan is Due, Generated, Paid or Expired. When the receipt is entered, the challan is created and its deductions stand under it. CA Mitra pays nothing.
- **Draft**: in the order of the official form, with DRAFT on every page (print, Word, Excel) until the return is filed. PANs are masked unless a person with the right asks for the full ones; that is logged.
- **Client's approval**: how, to whom and when the draft was sent, and the answer with its email or signed page. A yes holds for that draft only: when the return changes, the screen says "Ask again".
- **Return file**: written from the official formats, which are rows (`TdsLayout`), not code. The return remembers the version. Tab "Return file": the token question (filled from history), the CSI file, the totals, a clear "Continue" when more was deposited than deducted, two reports by tick, then all files of one go together: text file, .fvu, control totals, statistics, reports.
- **Nil**: a quarter without deductions can be declared nil with a reason; it is then read-only until that is taken back.
- **Form 138, Quarter 4**: the button says "Official layout not released yet". Protean's page, looked at again on 27-12-2026, still says "expected to be released soon". When it is out it goes in as rows.
- Protean's versions on that day, the same as built: 138 (Q1 to Q3), 140, 143, 144 v1.2 with FVU 1.2; 24Q v6.3 and v7.5 (Q4), 26Q v7.8, 27Q v7.5, 27EQ v6.9 with FVU 9.5.

### 8.4: does the official checking utility (FVU) run on the server?

**Yes, it can.** The package has no licence text that forbids it. It runs as a separate process with a time limit and a folder of its own that is deleted afterwards, and takes 5 to 8 seconds. It is a program with windows, so a small helper answers its messages. Where it runs:

| Where | What applies |
|---|---|
| A PC or server with Java, and `CAMITRA_FVU_DIR` and `CAMITRA_JAVA` set | The utility runs by itself after "Make the return file" |
| The live site on Render (free plan) | Not installed: no Java, too little memory. The user takes the text file and the CSI file, runs FVU on their own computer and brings the results back on the same screen. A .fvu of another return is refused |

"No internet" for the utility is not enforced by CA Mitra; nothing in its run needs the internet.

### Tests of 8.8

- The four samples of Protean (24Q, 26Q, 27Q, 27EQ) are read and written again, record by record the same.
- FVU, zero errors: 140 with 2 challans and 4 payees, 138 Q2, 144, 143, 26Q of FY 2025-26, and also 24Q Q4 with salaries, 27Q and 27EQ. **All with book-entry challans of a made-up government office**: for bank challans the utility wants the bank's CSI file, and that cannot be made up.
- **Not passed yet: the correction.** It comes with 7T, and FVU takes a correction only together with a genuine consolidated file (.tds) from TRACES: it checks a control number that only TRACES can give. That number is not made up here. **Also not passed: a return with bank challans** (needs one real CSI file).
- In the browser: `o1` payment sheet, `o2` draft to checked file, `o3` what stands in the way. At 1366 x 768 and phone width.
- All tests of the app, old and new: **1,521 passed** (27-12-2026).
- Installed on this PC on 27-12-2026. The checking utility lies in `%LOCALAPPDATA%\CAMitra\fvu`; `backend/.env` names that folder and Java.

### Where the utility differs from the published text (the utility was followed)

- 138: the count of salaries is "0", not empty. 144: the foreign address only for remittance code 16 with reason C and no PAN. 27EQ: "non-resident" only for a buyer without PAN. 24Q Q4: the qualifying amount stays empty for sections that have none.
- Rows without a PAN: FVU refuses 143 and 27EQ when fewer than 85% of the rows have a valid PAN (to the nearest whole row: 4 of 5 passes, 8 of 10 does not). It has texts with other limits for 138, 140, 24Q and 26Q too, but does not apply them: measured with 1 of 2 rows, all accepted. CA Mitra does the same.
- Reason C (no PAN) needs a rate of at least 20%.

### 8.2 is only partly done

"Send to client for approval through the portal": CA Mitra has no client portal. The draft is sent from the firm's own email, and the sending and the answer are recorded.

### Not tried with real files

| What | Why | What is needed |
|---|---|---|
| Result file of the PAN check | No public description of the file was found. The reader goes by the headings and words in it | One real file |
| Challan receipt (PDF) | Written from the known wording of the receipt | One real receipt |
| CSI file | The layout is not published. The file is refused with a message | One real file, or the layout |
| Consolidated file (.tds) of TRACES | Its layout is published nowhere. It is read by the positions of the regular format; a line that does not fit is refused, not guessed at | One real file with its password |
| PAN service | No contract yet | Name and papers of the provider |

## Stage 7T

### Built

- **Filing** tab with five steps: file ready, reviewed by, uploaded, verified, receipt saved. An approval holds for one file: when the return changes, it has to be approved again. Nobody approves a return they prepared (the existing maker-checker). The values to choose on the portal each have a Copy button. The ZIP for the portal needs the right to file and the right to see full PANs, and taking it is logged. "Open the portal" opens a tab; CA Mitra does not log in there and submits nothing.
- The receipt PDF is read (acknowledgement number, token number, date), the user looks and confirms, and the return is locked. A receipt of another TAN is refused; one that reads like another form or quarter asks once more. "Filed already, without CA Mitra" takes the token number and the date.
- The portal step stands behind an adapter (`tds/filing/portal.py`), so that an authorised API can be added.
- **Status**: accepted, processed, with defaults as three separate facts, the whole history, a reminder two days after filing. All filed returns of the firm on one page (`/tds/status`), filters, Excel, and the list of TRACES to change many at once after a look at what it would change. A rejected return is begun again from what was sent.
- **Requests at TRACES** (consolidated file, Justification Report, certificates) with number, day and a reminder the next day, and the **proof**: one challan with up to three PANs and amounts, exactly as filed, with Copy buttons.
- **Defaults**: the Justification Report is read (Excel, CSV, ZIP) or typed. Each default has one plain line, its challan or deductee, and what to do: pay, correct the challan, correct the PAN, put it under another challan. The button goes to that row in the correction.
- **Correction**: starts only from the consolidated file. Old and new side by side, only what changed is sent, the types C1, C2, C3, C4, C5 and C9 follow from the changes. "Put back" undoes one change, "Discard" the whole correction. Paper "What changed" for the client.
- A filed return cannot be changed by any route. A test calls every address of the TDS API for it.

Files: `backend/apps/tds/filing/`, `backend/apps/tds/correct/`, `tds/models.py`, migrations `tds.0007`, `portal.0002`; `frontend/src/tdsFilingApi.ts`, `components/Tds{Filing,Requests,Defaults,Changes}.tsx`, `pages/TdsStatus.tsx`.

### Tests

- 9.5 a, b, c pass, word for word as in the prompt (`tests/test_tds_stage7.py`), with 34 more in that file and `test_tds_stage7_more.py`.
- In the browser, at 1366 x 768 and 390 wide: `q1` from the checked file to the receipt with two users, `q2` status, request, proof and correction, `q3` defaults, firm-wide list, rejected return.
- **Not passed: FVU on a correction.** The utility stops without a genuine consolidated file, because that file carries a control number only TRACES can give. It is not made up here. What is in the correction file was compared field by field with the published correction formats instead.

### Assumed, because nobody has published it. Please try with one real file each

| What | What was assumed |
|---|---|
| Hash in the correction file | The field "hash" of the header takes the file hash of the consolidated file |
| Only the allocation of a 2025 challan changes | The first filed payment under that challan is sent unchanged with it |
| Y (cancel a statement) | The formats name it but give no layout, so it is not offered |
| Challan that the department has matched | No format says what may still change. Once the bank has confirmed a challan, its BSR code, date, serial number and total cannot be changed in a correction: the list shows an error and no file is made. How the total is divided can still be changed. CA to confirm |
| Return receipt, status list, Justification Report | The readers go by the headings and words seen in the videos. A file they do not understand is refused with a message |

### CA to confirm

- How long a statement of the 1961 Act can be corrected. The day is shown with that remark and does not stop anybody. Under the 2025 Act it is two years from the end of the tax year in which the statement was due, and after that it is a stop.
- The section of the 2025 Act for interest on an unpaid demand. It is not entered; the line says so.
- Type of payment 400 for a demand of the department (a row under Rates and dates).

## Stage 8T

### Built

- Tab **Certificates** on every filed return, and one page for the whole firm (`/tds/certificates`, with filters, Excel and PDF): needed, requested, ready, downloaded, signed, sent, overdue. Needed is every payee from whom tax was deducted in the return that counts; for a salary once a year, for all four quarters. Requested and ready are read from the request at TRACES of stage 7T. The last day comes from the due dates table.
- **Taking them in**: PDFs or a ZIP, looked at first, then filed. Whose a certificate is, is read in the file, in the row that names the payee. The name of the file is never used. Another TAN, form or period, or two payees in one file: not taken. Payees without a certificate and certificates without a payee are listed. A doubtful one (a signed one would be replaced by an unsigned one, a second one of the same payee) is taken only after a tick.
- **Challans**: F, U, P and O are read. U and O are shown in red with the challan, on the payee, on the firm's page and in the list before sending.
- **Form 16**: Part A from TRACES. Part B and Form 12BA are made from the salary as it was filed, not as it may stand now. "Look at the draft" has DRAFT across every page. "Take out to sign" gives a ZIP with Part A and B joined. Every page made here says "Part A is issued by TRACES".
- **Signing**: CA Mitra has no route for a DSC, so the files are taken out, signed with the firm's own program and brought back. No DSC password is asked for.
- **Sending** by e-mail, one payee at a time, after the list was confirmed. Each line carries a mark of exactly what was shown; if the file, the address or the PAN changed since, nothing is sent. Right before the mail leaves, PAN and TAN are read again in the file itself. Who sent what, when and where to is kept, also when it failed. "Given in another way" notes paper and other mailboxes.

Files: `backend/apps/tds/certs/`, `backend/apps/core/paper_pdf.py`, migration `tds.0008`; `frontend/src/tdsCertsApi.ts`, `components/TdsCertificates.tsx`, `components/TdsCertSend.tsx`, `pages/TdsCertList.tsx`.

### Tests

- `tests/test_tds_stage8.py`, 31 tests. The one of 10.6: the file of another payee is put into the database behind the program's back, with everything noted about it. It is refused, no mail leaves.
- In the browser, at 1366 x 768 and 390 wide, with a mail server on this PC that only keeps the mails: four payees from the request to sending. Every mail that left had only the PAN of its own payee in the attachment. A mail that the server refuses is shown as not sent. Form 16 with Part A and B as well.

### Assumed, because no real certificate has been seen

- The words and rows of Form 16, 16A, 131 and the others are taken from what is known about them. Please try one real Form 16A and one real Form 16, Part A and Part B. A certificate that is not understood is refused, not guessed.
- Whether a PDF is signed, and whether something was added afterwards, is seen. Whose signature it is, and whether it is valid, is not checked: a PDF reader shows that.
- The ZIP of TRACES is a locked data file. The PDFs are made from it with TRACES' own tool; that cannot be done here, and the page says so.

### Left out, and why

- **Client portal**: CA Mitra has none, so e-mail is the only way out. E-mail needs `CAMITRA_ALERT_FROM` and the `CAMITRA_MAIL_` settings; without them the page says so.
- A Part A that is signed already is not joined with Part B, because that would break the signature. Part B then goes to be signed alone, and both are sent.
- **Form 130**: the lines of its Part B are not published in what I have, so none is made. Its Part B from TRACES is taken. The lines are data (`own_part` of the form) and can be added.

### CA to confirm

- Since F.Y. 2018-19 the department asks employers to take Part B of Form 16 from TRACES too (notification 09/2019 of the DGIT (Systems)). The prompt wants Part B from here. Both work: a Part B or a whole Form 16 of TRACES is taken in and used instead. A CA should say whether the one made here may be given.
- The lines of Part B of Form 130, and the number of the statement of perquisites under the 2025 Act.

## Stage 9T

### Built

- Page **Forms by PAN** (`/tds/by-pan`, button on the TDS page): one form for one payer, one schedule and one month of deduction, as the portal has it. Schedules A rent, B property, C contractor, professional or agent, D virtual digital asset, E property from a non-resident (from 1-10-2026). The day of payment or credit decides the Act: before 1-4-2026 it is 26QC, 26QB, 26QD, 26QE. All of that is data.
- **Details**: the boxes of the schedule, all joint payers with their shares, and who was paid. The tax is worked out by the server while a payee is typed, and says how. Property: on the higher of price and stamp duty value; instalments go from form to form, and the last one takes what is left of the stamp duty value. Rent: once, in the last month of the year or of the tenancy. "Make their form" makes the form of a joint buyer for their own share, "Next instalment" the next form.
- **Worksheet**: every value in the order of the portal, each with Copy (the PAN is copied in full, and that is logged), "Open portal", and the sheet as PDF, Excel or Word. A person logs in, submits and pays there.
- **Filing**: acknowledgement number, challan and amounts are typed from the receipt; what does not agree is said and needs a tick. Then the form is locked, in the database too. A receipt PDF and the worksheet as it was filed are kept. Interest and late fee are worked out for the day of payment.
- **Form 132** (16B to 16E before): needed, requested, ready, downloaded, given, late. The PDF from TRACES is taken only if both PANs in it are the right ones.
- **TCS (27EQ, 143)**: the same screens with Collector, Collectee and Collection, also in the messages, the error list and the papers. Extra columns: amount received, reason, resident, permanent establishment, the buyer's own TDS. Certificate 27D / 133.

Files: `backend/apps/tds/bypan/`, `law.words()` and `law.told()`, migrations `tds.0009` and `tds.0010`; `frontend/src/tdsByPanApi.ts`, `pages/TdsByPan.tsx`, `pages/TdsPanForm.tsx`, `components/Pan*.tsx`.

### Tests

- `tests/test_tds_stage9.py`, 41 tests. The figures of the prompt: property 60,00,000 with stamp duty value 65,00,000 gives 65,000; car 12,00,000 gives 12,000; money sent abroad 15,00,000 gives 1,00,000.
- In the browser, at 1366 x 768 and 390 wide: a flat bought by two, worksheet, PDF, filing by a reviewer, Form 132; rent; three-part payment; a seller outside India; an old Form 26QB; a TCS return typed by pasting from Excel.
- `tests/test_tds_stage0.py` has a list of the locks in the database. The three new ones were added to it.

### Assumed, or not known

- The boxes come from the portal's own manual of Form 141, read on 28-12-2026. The form itself was not opened: that needs a login. The details of Schedule D (paid in kind) and the names of the boxes of the old forms 26QB to 26QE are not checked against the portal.
- The payment codes of Form 141 are not published. The boxes for them do not exist here.
- No real receipt of Form 141 and no real Form 132 was seen. The numbers of a receipt are typed, not read.
- A filed form is never changed here. If it was not filed after all, it is marked so and a new draft is made. Corrections of a filed Form 141 are made at TRACES.
- Form 132 is not mailed by CA Mitra: how it was given is noted by hand.

### CA to confirm

- Property: the limit of 50,00,000 is tested on the whole property, not on a share, and "50,00,000 or more" is liable. The manual says "exceeds" in one place.
- Rent: the limit is tested on the payer's own share of the rent of a month. Without a PAN the tax is not more than the rent of the last month.
- The rate for a non-resident seller, with surcharge and cess, is typed. None is loaded.
- Money sent abroad from an education loan: no TCS. The user types the rate 0 with a reason, or picks the official letter. Which letter is right (K or another) is for a CA to say.

## Stage 10T

### Built

- One row of pages at the top of every TDS page: Work, TANs, Tasks, Filed returns, Certificates, Forms by PAN, Reports, Tax audit, Rates and dates. The list of TANs that was the start page is now under "TANs", unchanged.
- **Work** (12.2, `/tds`): one line for each TAN with the tax to deposit, the return to file, the four quarters, challans that are not matched, PANs to correct, defaults with the amount, certificates to give, and the person in charge. Tiles and filters, Excel and PDF. A quarter counts as expected when the TAN had that form in an earlier quarter.
- **Reminders** (12.3): before the last day of a deposit (5 days and 1 day), of a return (15, 7 and 1) and of certificates (7 and 1), when something is late, and for requests at TRACES. One message for a person and a last day, about all their TANs. The days are rows under Rates and dates. They use the alerts CA Mitra already had: on the screen, as a number beside "TDS", and by e-mail where a mail server is set up. `manage.py poll_filings`, the daily job, makes them; without it they are worked out when the first person looks on a day.
- **Tasks** (12.4, `/tds/tasks`): made for a quarter from a template of eight steps, from preparer to reviewer, each with its last day. A step that CA Mitra can see is ticked by itself. The firm can have its own steps. The reviewer's steps cannot go to a person without the right to review.
- **Reports** (12.6, `/tds/reports`): year by quarter, deductions by deductee, section and month, challan register, interest and late fee, short deduction, PAN list, certificate list. Each as Excel, PDF and Word. PANs are masked; showing them in full needs the right and is logged.
- **Tax audit** (12.1, `/tds/audit`): clause 34(a), (b), (c) and 21(b) of Form 3CD, from the filed returns only. Total payments and the amount liable are typed from the books. Differences between the books, CA Mitra and the filed returns are listed. A reviewer confirms; the figures of that day are kept, and it is said when a return says something else afterwards.
- **Rights** (12.5): checked on the server for every address, before anything else is looked at.

Files: `backend/apps/tds/firm/`, models `TdsTaskStep`, `TdsTask`, `TdsAudit`, `TdsAuditLine`, migrations `tds.0011` and `filing.0003` (an alert may now be for a person and not only for a return); `frontend/src/tdsFirmApi.ts`, `pages/TdsTasks.tsx`, `pages/TdsReports.tsx`, `pages/TdsAudit.tsx`, `components/TdsBoard.tsx`, `TdsNav.tsx`, `TdsReminders.tsx`, `TdsSteps.tsx`.

### Tests

- `tests/test_tds_stage10.py`, 43 tests. One of them calls every address of the module with every method: without a login, without any right, and as a partner of another firm with the numbers of this firm. Nothing opens and nothing changes.
- 2,000 TANs with 4,000 returns on this PC: the page Work is made in 2.4 s, the reminders in 1.1 s, 16,000 tasks in 2.4 s. The number of queries does not grow with the TANs.
- In the browser, at 1366 x 768 and 390 wide: the board and its filters, making, giving away and closing tasks, own steps, all nine reports with their files, and the tax audit report from the filed return to the confirmation.

### Only partly done

- **"Send straight to the existing 3CD screen": there is no Form 3CD in CA Mitra.** The report is a page of its own, with Excel, PDF and Word. When a 3CD screen is built it can read this report.
- **"Suggest them from the trial balance if it exists": there is no trial balance in CA Mitra.** What the returns come to is offered instead ("Fill empty boxes from the returns"). That is the least it can be, not the figure of the books.
- "Compliance calendar": CA Mitra has none that is common to all heads. The last days stand on the page Work and come as reminders.

### CA to confirm

- The clause numbers of Form 26, which takes the place of Form 3CD for tax years from 1-4-2026. The official form could not be opened (the site refused), so no number is loaded. The firm types them on the page.
- Tax under a certificate for a lower rate stands in the columns "lower rate" of clause 34(a).
- The list for clause 21(b) has payments without tax, with less tax, and with tax that was not deposited by the end of the year. Whether and how much is disallowed is for the auditor.

## Stage 11T

### Built

- **14.1 Demo firm**: `manage.py seed_tds_demo` (only with `DJANGO_DEBUG=1`; it refuses on a live site and never touches another firm). "Demo TDS Office (made-up data)", logins `tds-preparer` and `tds-reviewer`. A company with two TANs: 140 for Q1 (filed), Q2 (filed, with a default) and Q3 (draft with things to correct) of 2026-27; 138 for Q1 and Q2 with 5 employees; 24Q for all of 2025-26 with the same 5 employees and their yearly salaries; 144 with one non-resident; 143 with one scrap sale; 26Q for Q4 of 2025-26; one correction (one PAN, type C5); one Form 141 (filed). Tasks and reminders too. Everything goes through the services the screens use.
- **"Demo"** stands on every page of a demo client and across every page of its papers (PDF, Word), in the head of its Excel files and in the names of its files. A list with real and made-up lines marks the made-up ones.
- **14.4 Numbers and form names**: the names of Form 15CA / 145 and 24G and the usual type of payment (200) were still written in code; they are rows now.
- A certificate that is made out to the PAN that was filed, while the PAN has been corrected since, was refused with "No such payee". It now says why, and what to do.
- Screens: full text on hovering over a cell that is too narrow, wider columns for PAN, rate and e-mail, dates of the superannuation fund and long lines of the salary sheet on a phone.

Files: `backend/apps/tds/demo.py`, `demo.json`, `management/commands/seed_tds_demo.py`, `tests/test_tds_stage11.py`, `tests/browser/`; small changes in the places named above. No migration. **Run `seed_tds` once after the update.**

### Tests

- `tests/test_tds_stage11.py`, 5 tests: the demo firm has what 14.1 asks for; "Demo" is on every page and in every kind of file, and never on those of a real client; two searches through the code, Python and screens, that fail when a rate, limit, section or form number is typed in.
- **14.2** `tests/browser/tds_journey.cjs`: one run in Chrome from the login to the tax audit report: client, TAN, deductor, Excel import with a wrong row, PANs and challan checked, an invalid PAN and its shortage put right, draft and the client's yes, return file with **no errors in the official utility**, approval by a second person, receipt, locked, defaults, correction of type C5, certificates, audit report confirmed. Passed in 120 seconds, no error in the browser or on the server. The deductor is a made-up government office that pays by book entry, because for a bank challan the utility wants the bank's own file. The papers of the portal and of TRACES are made up.
- **14.3** every TDS page of the demo firm, 157 of them, at 1366 x 768 and at 390 wide: nothing cut, no sideways scroll of the page, "Demo" where it belongs, no error.
- **14.4** what the search still finds, and why it may stay: 0.01 is the rounding to a paisa; 200, 5000 and 100000 are lengths of text, sizes of pages and most lines or bytes that are read; 201 in `filing/justify.py` is part of the words by which a heading of the department is known.
- **14.5** all tests of income tax, GST and TDS in one run: **1,679 tests, 1,679 passed** (28-12-2026). One test more came with the quicker GST screen, below; all GST tests were run again for that.

### Beside it

- The GST screen (`/gst/<id>`) stayed on "Loading" for long while the PC was busy. It looked the same returns up again and again: 157 questions to the database, now 105. 36 screens compared before and after: the same to the letter. `tests/test_speed.py` watches it.

### Only partly done

- **138 "with 5 employees, both regimes"**: the slabs of Tax Year 2026-27 are not loaded, so no yearly salary can be worked out for Form 138. The demo has the 5 employees in 138 with their monthly deductions, and both regimes in 24Q of 2025-26.
- **The correction** is made and compared with the official format, but not checked by the official utility: that takes a real consolidated file.

### In Winman's menus (section 13)

Surrender Registration: not needed. Format Wizard: the matching of the columns of one's own Excel (5T). Paste from Excel: in every table (2T). View previous returns: the quarters of every year on the page of the TAN (2T). PDF Digital Signer and Merge: no route for a DSC, files go out and come back; Part A and B are joined (8T). User Generated List: not built; the filters of the lists and the nine reports are there. **Transaction Based Report: not built, please say what it is needed for.** Form 12BA: with Part B (8T). NIL return: 6T. Online Correction: TRACES only, a person does it there. Add Challan: type C9 (7T).

## After the manager's video of 28-12-2026

The video (157 seconds, no sound) walks through Winman's entry screens for Tax Year 2026-27: forms 138, 140, 144 and 143, quarter by quarter, with the tabs Deductor, Deductees, Challans and Deductions. All of these were here already (2T). They were compared screen by screen. What differed, and what was done:

- **The old number beside the new one**: "138 (24Q)", "140 (26Q)", "144 (27Q)", "143 (27EQ)" in the Form box and in the line under the head of a return, and in the list of forms of a TAN. The old number is read from the row of the same purpose under the Act before (`law.earlier_number`); none is written in code. A year of the old forms shows no second number.
- **Surcharge and cess apart on 138 and 144**, on a challan and on a deduction, as on 24Q and 27Q. Section 4.3 of the prompt had them for the old forms only, because the official format of 2026-27 has one figure for the three. They are boxes one may leave empty. In the return file the three are written as their sum (challan: "Total tax Deducted"; row: "Total Tax Deducted" and "Total Tax Deposited"). The payment codes of a challan add up to its tax, as before. 140 and 143 still take one figure. The official utility (FVU 1.2) takes a 138 and a 144 made this way without an error.
- **A firm without a TAN** saw only tiles with zeros on the TDS page and did not find the screens. It now reads how to begin: add the TAN, pick the form and the quarter, fill the tabs in turn.

Left as they are, and why:

- Building and City of the deductor for 2026-27: the official format has no place for them (it has Post office, District and Country). The building is typed with the door number.
- "Details for Form 123 [12BA]" on the employee: here the statement of perquisites is made from the Salary tab.
- The Salary tab is there in every quarter, with a note; Winman shows it in quarter 4 only.
- "Bank Codes": here the BSR codes used before are offered. There is no serial "ID No." column on employees and deductions.

Files: `backend/apps/tds/law.py`, `returns.py`, `challans.py`, `deductions.py`, `making/writer.py`; `frontend/src/tdsApi.ts`, `pages/Tds.tsx`, `pages/TdsReturn.tsx`, `pages/TdsTan.tsx`. No migration and no seeding.

Tests: `tests/test_tds_known_numbers.py`, 13 tests, two of them with the official utility. All tests of income tax, GST and TDS in one run: **1,693 tests, 1,692 passed**. The one that did not is the stopwatch of `test_6_6_five_hundred_rows_are_quick` (6.8 seconds against 5, with the PC busy for the whole run; 1.9 and 3.0 seconds for the test when run by itself, twice). Its count of database questions passed (28-12-2026).

## Stage 12T: the screens as in Winman

The brief is `STAGE-12T-PROMPT.txt` with the sample `STAGE-12T-sample.html` (both stay on the office PC, not in the public repository). It wins over every earlier description of the TDS screens.

### Built

| Part | What | Where |
|---|---|---|
| A1 to A6 | A click on TDS opens the workspace with the file opened last, or the demo client on the first visit, or an empty New File. No TAN is needed to open or fill a screen. First save = "Create New File". Addresses `/tds/{file}/{form}/{quarter}/{screen}`. The nine pages of the firm stand behind "Firm view" | `work/files.py`, `work/demo.py`, `pages/TdsWork.tsx`, `pages/TdsWays.tsx`, `components/TdsNav.tsx`, `components/TdsDemo.tsx` |
| B1 to B9 | Menu bar, icons, info bar, selection line, table, buttons, totals line, key line; the page never scrolls | `pages/TdsWork.tsx`, `components/TdsWorkFrame.tsx`, `TdsWorkMenu.tsx`, `tds-work.css` |
| C1 to C12 | One turned table for deductees, challans, deductions and salary: a record is a column, the list opens in the cell, what fills itself, paste, right-click | `work/table.py`, `work/moves.py`, `components/TdsWorkTable.tsx`, `TdsWorkList.tsx` |
| D1 to D6 | The rows of every screen, of 2026-27 and of the years before | `official/work.json` (rows of the table `TdsScreenRow`), `work/form.py`, `work/table.py`, `work/salary_screen.py` |
| E (TD-01 to TD-35) | Every list as rows of the database | `official/work.json`, `work/lists.py` |
| F1 to F6 | All menus and the right-click menus | `official/work.json`, `work/menus.py` |
| G1 to G20 | Windows and reports, with Excel | `work/windows.py`, `work/papers.py`, `work/errors.py`, `work/helps.py`, `components/TdsWork{Files,Return,Online,Reports,Windows}.tsx` |
| H1 to H12 | The windows of the salary screen | `work/salary_windows.py`, `official/work_salary.json`, `components/TdsWorkSalary.tsx` |
| I1 to I4 | The demo client | `official/work_demo.json`, `work/demo.py` |

Migrations: `core.0009`, `tds.0012`, `tds.0013`. None changes or deletes client data. After the update run `seed_taxrules`, `seed_sheet` and `seed_tds`; `seed_tds_workspace --firm N` puts the demo client into a firm (`seed --demo` does it for the demo firm; other firms use File > Open demo client).

The old pages with tabs (`TdsReturn`, `TdsBring`, `TdsDeductor`, `TdsMake`, `TdsPaste`, `TdsSalary`, `TdsTable`) are gone: there is one TDS module.

### Tests

- `test_tds_stage12.py`: J6, J7, J8 and the demo client. `test_tds_stage12_brief.py`: J3, J4, J13, compared with the text of the brief itself (skipped where the brief is not there). `test_tds_stage12_work.py`: J2, J9 to J12, J14, J15 and what was found on the way.
- J1, J2, J5, J7 to J9, J11, J12, J14, J15 and J17 were also done in Chrome, on a throwaway database.
- `tests/browser/tds_journey.cjs` was rewritten for the workspace: from the login over typing, Excel, checks, draft and return file (no errors in the official utility) to approval, receipt, lock, defaults, correction, certificates and the audit report.
- J16: all tests of income tax, GST and TDS in one run, three groups side by side: **1,839 tests, all passed** (31-12-2026). One of them (`test_public_site.py`) needed the package `whitenoise`, which was not installed on this PC; it is now.
- Tests that were changed because the page or the data they looked at changed: `test_tds_stage2.py::test_deductor` (fields of the deductor), `test_tds_stage3.py::test_5_9...` and `test_tds_stage8.py::test_10_3_the_lines_of_form_130...` (they expected that the salary tax of 2026-27 cannot be worked out), the fixture `next_year` of `test_stage4.py` (same reason). No expected figure was changed.

### Decided (say if one should be different)

- A New File is a real TAN record with an empty number, on a client that is marked `unsaved` until the first save. Such clients are in no list.
- **A.Y. 2027-28 is loaded for the salary of TDS only**, because J6 and J7 need it. Every other part of the program still refuses that year. All its rows are "CA to confirm".
- The mark in the menu bar uses the quick checks; the full list of findings runs before the return file is made. Findings that do not stop the return stand under "Warnings".
- PAN and TAN are shown in full inside the workspace, where they are typed, and masked everywhere else.
- "Import 25-26 files" takes the deductor and the deductees, not the figures.
- "Revised > From this file" says that TRACES wants its own consolidated file for a correction.
- A Central or State Government office without a challan number: an empty Type of Payment means book entry.
- PAO and DDO codes are kept in the file of 2026-27 too, but the official format of that year has no place for them. Post office and District have no place in the format of the years before.
- The department's name of a payee can be noted by hand after a look at the portal. It is never made up.
- "House Property income" takes the rent received; the 30% are taken off here. One superannuation fund for each employee.
- Buttons that Winman does not have: "More", "Correct", "Accept warnings".
- The demo client has no working link to a government site.

### Grey in the menus

- Tools > PDF Digital Signer > Sign: the token with the signature is on the user's own computer; a page in a browser cannot reach it.
- Entries that do not belong to the form that is open (for example Form 130 while 140 is open).
- Not grey, but not possible yet: the return file of Form 138 Quarter 4 of 2026-27. The official layout of its salary annexure is not published.

### ASK: no recording showed these. They are built from the brief

- the open lists of 2026-27: Section, Reason, Nature of remittance, Nature of Goods
- the screens Deductee and Challan of 140, 144 and 143, and Salary of 138 Quarter 4, for 2026-27
- the rows under "Details for Form 123 [12BA]" and under "Ministry Name"
- the sub menus of: Revised return data-entry, View previous returns data, PDF Digital Signer, PDF Merge Utility, Others (Tools and Online), Open Saved Forms, Other Forms - online, Transaction Based Report, the three of Form 141 / 132, Acknowledgement Receipt, Online Correction in TRACES, Add Challan, e-Return acceptance Status, Download Challans; and the whole Help menu
- the bulb, the last two icons, "Due dates", the entries of Search In other than All
- the lists of Winman for 24Q, 27Q and 27EQ

### CA to confirm

- Slabs, rebate, standard deduction and limits of the salary of Tax Year 2026-27 (new regime and opting out), and J7: Anand Shetty with the old regime 2,11,500.
- No PAN (J10): commission 20%, purchase of goods 5%, scrap 5%; for TCS twice the rate, at least 5%, at most 20%.
- The two ways of counting months of interest: 120 by actual months, 180 as the department counts.
- The section numbers and words of the 2025 Act in the lists, and every rate that is still marked under "Rates and dates".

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
10. An over-used challan is a warning while typing. The official format does refuse it, so it becomes an error when the return file is made.
11. When a PAN turns out to be invalid, the tax that was deducted stays as it is, and the check shows the shortfall. It is never changed by itself.
12. A late fee is worked out for the regular return only.
13. TDS from a superannuation fund is not counted in the shortfall on the screen, although the total in the official file includes it. CA to confirm.
14. The rule that the old regime cannot be chosen after the due date binds a person's own return, not the employer's salary record.
15. The limits of validation in the income tax module that matter only for filing an ITR do not stop an employee's record. They are not repeated in the TDS error list either.
16. TAN and PAN are masked in reports and lists too. Showing one is logged.
17. Whole rupees on the payment sheet, rounded up, so that a challan never falls short of its deductions.
18. A challan that was made can be paid for 15 days (a row under Rates and dates). CA to confirm.
19. Major heads 0020 and 0021 are kept for the 2025 Act too. CA to confirm.
