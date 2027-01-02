# CA Mitra: Income from Salary (AY 2026-27, ITR-1)

A computation sheet for a CA firm: clients, a Winman-style keyboard-first sheet covering all five heads in statutory
order, the full salary head with its schedules, imports of Form 16, Form 26AS and AIS with a review before anything is
used, the AIS compared with the computation, document tracking and validation, a maker-checker approval flow, and the road from an
approved computation to a filed and processed return: ITR Info, errors and warnings, challans, the ITR-1 e-return file, and the
queue after filing. For a firm with many returns: settings at four scopes, a change log, a pipeline, last year's data carried forward,
search, and a lookup of where anything is entered. GST returns are typed in and worked out as well (`apps/gst`): GSTR-1, GSTR-3B, IFF, PMT-06, CMP-08, GSTR-4, GSTR-9 and GSTR-9C, by typing or by import, GSTR-2B is reconciled with the purchases in the books, and each return is followed to the portal and back. Django + PostgreSQL do every calculation; React only draws what the server sends.

## Folder structure

```
ca-mitra/
  venv/                     Python 3.14 virtual environment (not committed)
  docker-compose.yml        optional PostgreSQL 17 container
  Dockerfile, render.yaml   the app on a public address (see "Live on Render"); backend/start.py is what the server does at every start
  .github/                  every push: all tests on Linux, and the image started and used like on Render's free plan
  backend/
    config/                 Django settings, urls (everything under /api)
    apps/core/              firm, users (preparer / reviewer / partner), clients, append-only audit log,
                            PAN / TAN / Aadhaar checks, age band, AY helpers; statuses.py (the sixteen assessee statuses);
                            clock.py (the one place that says what day it is)
    apps/taxrules/          rule tables keyed by AY: slabs (tax_year), parameters (tax_year_param),
                            head rules with cap formulas (head_rule), section labels (section_ref);
                            each row is for an assessee status and a regime (ALL = every one without a row of its own);
                            the safe formula evaluator; seed + print commands
    apps/computation/       the sheet schema (sheet_seed.py), engine.py (one recalculation for the whole tree),
                            schedules for house property / other sources / VI-A / TDS / challans / relief,
                            advance_tax.py (interest u/s 234C, instalment by instalment),
                            heads.py (which heads of income a status can use, year by year),
                            ladder.py (slabs, rebate, surcharge, cess by the rates of any one year), fixes.py (what the buttons beside the errors do),
                            tree.py (what the React sheet draws), services.py (every change goes through here)
    apps/salary/            section 10 / 17 calculators (services.py) and the salary schedules:
                            employer details, salary detail with month-wise HRA, monthly table, Form 16, 89A;
                            routes.py (one employer, one way of entering the salary), relief89.py (relief u/s 89, four forms)
    apps/documents/         documents, document requests, validation rules SAL001-SAL016, ITR001-ITR019, REG001-REG004 (regime option), SET001-SET002 (settings that change a figure), CMP001,
                            in entries.py: entered twice, begun and not finished, or claimed without its figure (NPS, DUP, JJA, REL, SAT, ROW),
                            IMP001 (import differs from the computation), AIS001 (income on the AIS that is missing here), OVR001 (figure typed over), FRM001-FRM006 (form, regime option, filing dates)
    apps/imports/           staging.py (the one road for every import: read, stage, review, commit, exception report),
                            rollover.py (last year's return, on the same road), form16.py + parser.py, form26as.py, ais.py, ais_map.py (AIS code -> row, as data),
                            comparison.py (AIS against the computation), authority.py (what an import may write)
    apps/portal/            saved e-filing logins (vault.py, encrypted), the "Download 26AS, AIS & TIS" action,
                            documents the portal has queued, connector.py (the interface to the portal; none is shipped)
    apps/filing/            everything after the figures are right: itr_fields.py (the questions of each form, by year), info.py,
                            schema.py + data/ (the department's JSON schema), itr1.py (the e-return), itr1_rules.py (its cross-checks),
                            checks.py (errors and warnings), challans.py, chain.py (making the file, recording the filing),
                            postfiling.py (status history, intimations, differences, closing), alerts.py
    apps/practice/          the work of the firm: settings.py (four scopes), changes.py (change log in words), pipeline.py (phases),
                            regime_option.py (Form 10-IC, 10-IEA), finder.py (search, reverse lookup, the lists to read)
    apps/gst/               GST: models.py (start there), periods.py, rules.py + seed_data.py (figures by date), registrations.py (type, scheme,
                            what is due), entries.py (rows and cells), history.py (over all periods), masters.py (goods, customers, suppliers),
                            forms.py (tables and columns of each form), grid.py (a schedule as a table), sums.py, hsn.py (HSN summary),
                            series.py (documents issued against the numbers), links.py (a note and its invoice), whole.py (tables sent as a whole),
                            figures.py (forms with fixed rows), setoff.py (credit, cash, interest), screens.py (the return screen),
                            screen_views.py, reading.py (reads once per screen), services.py (work with the portal), adapters/, vault.py, settings.py,
                            einvoice.py (fetch first), drift.py (changed after it was sent),
                            matching.py (which purchase is which entry of GSTR-2B), reconcile.py (what is decided, what counts, what comes over from the
                            month before), recon_screen.py + recon_views.py, compare.py (GSTR-1, 2B and 3B before filing; only in GSTR-2A),
                            ims.py (Invoice Management System: rules and answers), ims_screen.py + ims_views.py, ims_issued.py (what customers did),
                            ims_file.py (answers for the portal),
                            lifecycle.py (the way of a return to the portal), validate.py (the checks before it), amend.py (amendments, GSTR-1A), kept.py
                            (records of what was deleted, refused or sent), pay.py (challans), filing_views.py,
                            annual.py (GSTR-9 and 9C as forms), yearend.py (a year across the returns it was declared in), annual_screen.py (their lines,
                            GSTR-9 -> GSTR-9C -> DRC-03), annual_checks.py, annual_recon.py (the year against GSTR-2A and 2B), annual_file.py,
                            certify.py (who signs and files, DSC, documents), annual_views.py,
                            menu.py (the menu "Forms" and the instructions) + menu_views.py, yearbook.py (the year's returns and statements in one list),
                            paper.py + paper_files.py (copies to read: Excel and Word), tasks.py (forms filled in on the portal, as tasks)
    apps/tds/               TDS and TCS: models.py, law.py + seed_data.py + official/ (Acts, forms, rates, codes, file formats as rows), rates.py (which rate and why), returns.py,
                            deductor.py, people.py, challans.py, deductions.py, grids.py (the tables of the screens), salary.py (24Q / 138, on the salary engine),
                            interest.py, checks.py, findings.py (the error list), bank.py, pan_check.py, pay.py (payment sheet), draft.py, reports.py, rights.py, demo.py;
                            intake/ (imports), making/ (return file, fvu.py), filing/ (review, receipt, status, defaults), correct/ (corrections),
                            certs/ (certificates), bypan/ (Form 141), firm/ (work, reminders, tasks, reports, tax audit)
    apps/gst/intake/        GST imports, on the staging of apps/imports: tally.py + mapping.py (columns of a register), portal_json.py (GSTR-1, 2A, 2B, 9),
                            gstr4a.py, workbook.py (Excel out and back), routing.py (which table a line goes to), board.py (what the lines come to),
                            targets.py (what is there already), formulas.py, base.py (commit and report), service.py (what the screen does), fetching.py,
                            typed.py (purchases typed into sheets)
    tests/                  pytest suite (1680 tests; the public site: test_public_site.py; GST: test_gst_stage0.py to test_gst_stage5.py; statuses: test_statuses.py; the salary corrections: test_salary_fix.py; the deductions list: test_deductions.py; the salary screen: test_salary_part_b.py; the full salary lists: test_salary_part_c.py; the calculators: test_salary_part_d.py)
  frontend/
    src/api.ts, types.ts    typed API client
    src/pages/              Login, Clients, ClientPage, Computations, Sheet, ItrInfo, Imports, ImportReview, PostFiling,
                            PipelinePage, ReferencePage (where to enter), SettingsPage, Gst (all GSTINs), GstScreen (one GSTIN, one period), GstImport (one import), GstMasters,
                            GstHome, GstIms, GstChecks (the comparison before filing, and what is only in GSTR-2A),
                            GstAnnualPipeline (GSTR-9, 9C and DRC-03 of every client)
    src/components/         PickerMenu (the one drop-down), ScheduleDrawer (any schedule, nested to any depth),
                            StatementDrawer (a read-only working, e.g. 234C), AisDrawer (AIS comparison), UploadBox,
                            PortalCard (26AS / AIS / TIS of a client), IssuesPanel + Checks (errors and warnings),
                            ChallanDrawer, FilingDialog, AfterFilingDrawer, ClientForm,
                            Finder (Ctrl+F), ChangesDrawer, SettingsTable, OptionDialog; for GST: GstWindow, GstBar (menus), GstRows (main screen), GstSchedule + CellGrid + CellList (rows), GstForm + FixedRows
                            (fixed rows), GstPayment (PMT-06), GstDialogs, GstinDialogs, GstCard, GstSettings, MasterForm, Combo, useLostKeys;
                            for its imports: GstImportDialog, GstMapping, StagingGrid, GstImportParts (document, report, log), GstDrift, GstInward;
                            GstPurchases (B2B, B2B RC, notes), GstYearly (the year), GstPurchase (one purchase with several rates), PasteWindow; GstFiling (the steps to the portal, history, records), GstAmend, GstChallans, GstKept;
                            GstAnnual (next year's returns, adjustments, certification, yearly reconciliations, the whole form)
```

## Running it

PostgreSQL 17 must be running (local service, or `docker compose up -d`, which listens on 5433).

```powershell
# backend
cd backend
copy .env.example .env            # then set DJANGO_SECRET_KEY and the database password
..\venv\Scripts\python.exe manage.py migrate
..\venv\Scripts\python.exe manage.py seed --demo     # rule tables, sheet, return forms, validation rules, demo firm + users
..\venv\Scripts\python.exe manage.py credential_key  # once: the key that encrypts saved portal passwords (into .env)
..\venv\Scripts\python.exe manage.py runserver 127.0.0.1:8230

# frontend (another terminal)
cd frontend
npm install
npm run dev                        # http://localhost:5241, /api is proxied to :8230
```

Demo logins: `preparer` and `reviewer`, password `camitra-demo` (override with `DEMO_PASSWORD` before seeding).
Demo clients: Meera Rao (the specimen Form 16 in `backend/apps/imports/tests_fixtures/` is hers) and Suresh Sharma
(born 1 April 1966: a senior citizen for AY 2026-27).

Checks:

```powershell
cd backend;  ..\venv\Scripts\python.exe -m pytest tests        # 1680 tests
cd frontend; npm run typecheck; npm run build
..\venv\Scripts\python.exe manage.py print_taxrules              # every rate and limit, for a CA to tick
```

## Live on Render

One web service on Render (Django serves the API and the built page), described in `render.yaml`, and a PostgreSQL 17 database at Neon.
Render itself allows only one free database in a workspace and deletes it after 30 days.

1. At <https://console.neon.tech> make a project: PostgreSQL 17, region **AWS Asia Pacific (Singapore)**, the same city as the web service.
   Press **Connect** and copy the connection string. It holds the password of the database: it belongs on Render and nowhere else.
2. Open <https://render.com/deploy?repo=https://github.com/rakeshaa2002/winman--camitra->, sign in, paste the string as `DATABASE_URL`,
   press **Deploy Blueprint**. For a service that is there already: its **Environment** page.
3. When the service `ca-mitra` is live, open its address. The first login is `admin`; its password is the value of
   `CAMITRA_ADMIN_PASSWORD` on the **Environment** page of the service (Render makes one up).
4. Other users: `/admin/` -> Users -> Add. After saving, choose the firm and the role (preparer, reviewer, partner). A return is
   approved by somebody other than its preparer, so a firm needs at least two users. Rename the firm under `/admin/` -> Firms.

Do not make the service by hand (New -> Web Service): that way it has no database and no settings, and cannot start
(`DATABASE_URL` missing in its log).

**From a push to the live site.** Every push to `main` runs `.github/workflows/check.yml` on GitHub: all tests against PostgreSQL 17, the
types of the page, and the Docker image built, started and used with the limits of the free plan. Render waits for these checks
(`autoDeployTrigger: checksPass`) and deploys only when all of them have passed; with a failed check the site stays on the version before.

What to know:

- **Free plans.** The site sleeps after 15 minutes without visitors and needs about a minute to wake; `plan: 0.5c-512mb` in `render.yaml` keeps
  it awake ($7 a month). Neon's free plan: 1 GB, 100 compute hours a month, asleep after 5 minutes (awake again within a second), and a way
  back of at most 6 hours. That is no backup: take one of your own (`pg_dump`) or a paid plan before real clients are entered.
- The string may be pasted as Neon shows it: `config/dburl.py` takes off quotes and `psql`, and uses the direct address instead of the pooler.
- **Never change `CAMITRA_CREDENTIAL_KEY`**, and keep a copy of it: without it the saved portal passwords cannot be read.
- Uploads are kept in the database (`apps/core/storage.py`), because the disk of the server is emptied at every restart.
- `seed --demo` is never run there: its logins have a password that stands in this file.
- A name can be tried ten times in 15 minutes at the login (`apps/core/auth.py`).
- An address of your own goes into `DJANGO_ALLOWED_HOSTS` as well (comma between two).
- Tables and rules are made while the image is built and loaded into an empty database (`backend/start.py`). A new version of the
  code runs `migrate` and `seed` once.

## How the important parts work

**Money.** `Decimal` end to end (`DecimalField(15, 2)`, decimal literals in formulas, decimal strings in JSON). Values are
held to the paisa; the only rupee rounding is s.288A (total income to the nearest ₹10) and s.288B (tax payable / refund
to the nearest ₹10), each applied once on its own row.

**Rules live in tables, keyed by AY, assessee status and regime.** Slabs, the standard deduction, 87A limits and marginal relief, surcharge bands
and the 15% cap, cess, 234A/B/C/F, HRA percentages and metro cities, gratuity / leave / pension limits, Rule 3
perquisite percentages, VI-A caps and the regime switch for each section are rows, not code. A new AY is new rows, and so
is a new option for a status: the regimes offered are the ones its slab rows name (`RuleSet.regimes`). Labels take their
figures from the same rows ("Tax @ 22%"). A test (`test_no_rate_or_limit_is_typed_into_the_code`) fails if a rate or
limit is typed into Python. What stays in code, and why: 12 months / 30 days / 100 per cent and rupee-paise rounding
(arithmetic, not law); ages 60 and 80 (the names of the age bands); the 12-month holding test and the 31-01-2018 value of
s.112A (they define which gain the row is for); the confidence marks of the Form 16 reader (0.97, 0.12...: not tax).

**One sheet for sixteen statuses.** Individual, HUF, partnership firm, LLP, domestic and foreign company, AOP, BOI, private
discretionary trust (PDT), the same three at the maximum marginal rate (AOP-MMR, BOI-MMR, PDT-MMR), trust filing ITR-7, co-operative
society, local authority and artificial juridical person share every row definition. `core/statuses.py` holds what the screens need to
know about each (labels, PAN letter, who signs, residence). `SheetNode.status_visibility` says for whom a row exists, `regime_visibility`
under which regime, and `predicate` covers facts (DTAA income: non-residents; 80GGA: no business income). The note above the sheet counts
each reason separately. The minimum tax is one block: section, rate, floor, base and credit section come from the rate table (AMT u/s
115JC or MAT u/s 115JB), and where it is excluded the block stays with its reason. The tax of every status is computed; the e-return file
is made for ITR-1 only.

**Heads of income closed to a status (`computation/heads.py`, table `status_head`).** Nine heads (salary, self-occupied and let-out
property, special business, business, profession, long- and short-term gains, other sources), one line for each status and year: open, or
closed with the reason. A closed head stays on the sheet as one grey line that says why; it takes no figure, no picker offers it, and an
import that meets it reports the figure instead of entering it. The lines for A.Y. 2026-27 follow the practice's Excel list of 24-12-2026
(`sheet_seed.CLOSED_HEADS`); they say what the screen offers and are not a legal opinion. Another year has its own lines: a year without
them is refused, not guessed.

**Changing a client's status.** Drafts take the new status with its rows, rates, regimes and form. Nothing entered is deleted: what the
new status has no row for is kept, listed as "kept, not counted", and counts again if the status is changed back. A filed return stays as
it was filed; its revised return takes the new status. While a return is in review or approved the change is refused.

**What an import may write (`SheetNode.import_authority`).** SOURCE: the import writes it. ENGINE: the import never writes
it (standard deduction, rebate, interest, cess, surcharge, the 80CCE ceiling). SOURCE_CHECK: the imported figure is kept
beside the computed one and a difference raises IMP001. Importers ask `apps/imports/authority.py`; none decides for itself.

**Return chain.** A filed return cannot be changed. A revised, updated, rectified or discarded return is a new computation
that points at the one it supersedes; the original acknowledgement number and filing date come across by themselves and
stay editable. After a discarded return a fresh one can be started. Marking a return filed after the due date makes it
139(4).

**Age band (`core.services.age_band`).** The Act tests the age reached during the previous year, and in law a person
attains an age the day before the birthday. So the test is the age on 31 March: born 1-4-1966 is 60 on 31-3-2026 and a
senior for AY 2026-27; born 2-4-1966 is not.

**The tax ladder.** Net tax liability, TDS / TCS, Advance Tax, Total prepaid taxes, Balance Tax, interest u/s 234A / 234B / 234C,
fee u/s 234F, Net tax payable, Self-assessment tax paid, Balance tax payable or Refund due. "Total Income" is followed by "Total
income (rounded u/s 288A)"; the s.288B rounding is the line under the last row.

**Interest u/s 234C (`advance_tax.py`).** The "..." on the row opens five columns: 15-Jun, 15-Sep, 15-Dec, 15-Mar, Final. The due
percentages (15 / 45 / 75 / 100) and the ones that avoid interest (12 / 36) are rate-table rows. Dividends and 112A gains
with a later date are left out of the earlier instalments; income with no date is taken to have arisen before the first one,
and the schedule says so. Presumptive business income (44AD, 44ADA) owes a single instalment on 15 March.

**House property (`computation/house.py`, `components/HouseForm.tsx`).** One window for one house of any type, after the user's sample of
26-12-2026; it opens from the house and from the "..." of its rent and interest. `calc()` is the sample's, with the limits from the rule
table; the browser asks for it (`/preview`). The figures stay in the rows of the block, so a house entered before opens with them, and
`store()` writes them back; what the type of the moment does not show is kept with the block. Changing the type moves the same block. All
self-occupied houses share one limit, the first house first (`engine.own_house_interest`). HP001: a saved house still lacks something,
such as the loan once the old regime allows the interest. The sample's 13 tests are in `tests/test_house_form.py`.

**Deductions under Chapter VI-A (`computation/deductions.py`, `components/DeductionForm.tsx`).** One list for the drop-down, after the user's
sample of 26-12-2026 (`deductions.js`): 62 items, each with who may claim it, its boxes, what the return asks for and the lowest form. Each
item is a row type of the sheet (`v_...`); its boxes are kept behind "...". `calc()` is the sample's, with the limits from the rule table, in
three rounds: all items, then 80GG, then 80G, each on what is left. An item the regime does not allow stays with 0 and counts in the
comparison. 80CCD(2) keeps its row and takes its amount from the salary, so it is never counted twice. Rows of before (`d_...`) keep their
forms and amounts, use up a shared limit first, and are no longer offered. The ITR-1 file joins both (`filing/joined.py`). VIA001: the
details the return asks for are missing; VIA002: an error of the item. The sample's 19 tests are in `tests/test_deductions.py`.

**One computation sheet for five statuses (`apps/sheet`, `pages/ItemSheet.tsx`, the page `/computations/<id>/items`).** Individual, HUF,
firm or LLP, domestic company and foreign company, after the user's sample of 26-12-2026. The seven rule files of the sample are in
`apps/sheet/rules/2026-27/` exactly as supplied (`tests/sheet_pack/sha256.json`) and run on the server inside Python (`quickjs-ng`,
`rules.py`): the browser never computes. Limits and rates of this sheet are therefore in those files, one folder per year, and not in the
Law Library; a change of a rule is a new file from the CA. `view.js` is ours: it turns a client and the worked figures into the lines the
page draws. A row is kept as its code and its boxes (`ItemRow`), a document answer as `DocumentAnswer`. Changing the status or the regime
keeps every row and counts 0 for what does not apply.
*Beside the earlier sheet.* When a return is first opened here, the figures of the earlier sheet are taken over once (`carry.py`), nothing is
changed there, and what has no place here is listed on the page. Approval and the return file still come from the earlier sheet; the filing
window says so when the two disagree, and names the pending documents. *Form 16* (`form16.py`): the browser takes the words out of the PDF
(`vendor/pdf-lib.js`; a password stays there), the server runs the supplied reader, fills the rows and keeps the file. *Form 26AS*: its
deductors are filled when the sheet is first opened; a later difference is shown with a button. Tests: `test_computation_sheet.py` (the 25
demo clients, every row of the list) and `test_sheet_form16.py` (the sample PDFs).
"Print or save PDF" makes the computation for the client in the layout of the user's `ca-mitra-25-computations.pdf` (`paper` in
`view.js`, `ComputationPaper.tsx`): only what counts, with amounts taken off in brackets.

**House property loss.** s.71(3A) shows the loss, the Rs 2,00,000 cap, what is set off, what is not, and what is carried forward
(s.71B). For a self-occupied house s.24(b) itself stops at Rs 2,00,000: the interest above it is not a loss, so nothing is carried
forward. Under s.115BAC(2) and (3) the loss is neither set off against other heads nor carried forward (`hp_loss_carry_forward`).

**A figure typed over a computed one.** Rows that apply a rule can be typed over; totals cannot (`SheetNode.typed_over`). The cell is
marked, the source reads Manual, and OVR001 names both figures until a reviewer acknowledges it with a reason. It is asked again if either
figure changes, and in a revised return. An override belongs to the regime it was typed under. The row's ✕ restores the computed figure.

**One-line rules.** Each computed row has `rule_text`, shown under the sheet for the row with the cursor (Ctrl+Up / Down visits every
row). Its figures come from the rate table or the return. The "?" is only on rows with a longer explanation (`long_help`).

**The sheet engine.** The sheet is a tree of nodes (`SheetNode`) with formulas in a restricted expression language
(no `eval`: only whitelisted syntax and functions). Dependencies are read from each formula and Kahn's algorithm orders
the nodes; a cycle is refused when the sheet is seeded. A missing value counts as 0. Formulas inside a repeating block
(Employer-N, Property-N) see that block's values; formulas outside see the sum across blocks, which is how the standard
deduction is given once at head level however many employers there are. Rows not allowed under the chosen regime are
hidden and counted in the note above the sheet. A formula that fails is reported (CMP001) rather than silently skipped.

**Keyboard and focus (Sheet.tsx).** One row has the cursor. Up / Down / Tab move between rows that take input (amounts,
pickers, schedules, employer and property blocks, "Add" rows) and skip headers and totals. Left folds the section
(the folded header becomes a stop, Right opens it). Typing a digit starts editing; Enter / Tab / arrow commits. Commits
are queued and sent together 500 ms after the last one; Ctrl+S sends at once. Enter on a picker opens an alphabetical,
type-to-filter list (each type once). Ctrl+Enter opens a row's schedule. Pasting a
column from Excel fills this and the following amount rows. Ctrl+Delete removes an inserted row or block; Alt+R marks
a row reviewed.

**Pickers (three levels).** The blank "Select from the list..." row is only a place to pick from; it is never a row of
the computation, so leaving it creates nothing. The menu opens with nothing highlighted: typing filters, Up / Down moves,
Enter selects, Esc closes. An option leaves the list once it is added (one per employer or head) and returns when the
row is deleted with its ✕ or Ctrl+Del. Only things a person can have several of repeat: properties, and inside forms
banks, loans, scrips, donations, challans and "Other" lines (`repeats` in `pick()`). Level 1 options are sheet nodes; options
inside a schedule are `option` nodes listed in `apps/computation/picker_catalogue.py`, and what an option means (its
fields, and the calculator behind its "...") is in the schedule class. A sub-schedule is an ordinary schedule whose data
sits in the row's `detail`, so nesting has no fixed depth (Salaries... > House rent allowance > least-of-three by month).
Options carry a regime visibility and are left out when the filing regime does not allow them. Options and heads that
need another ITR form are listed, take no figure, and say so when picked (`unavailable`).

**Caps.** A section's cap is shared by all its rows (two 80CCD(2) rows do not get 14% each). A row that is cut down shows
read-only lines beneath it: entered, the cap and its basis, used by the rows above, allowed.

**Salary as per Form 16 (`salary/schedules.py` `Form16`, `components/Form16Form.tsx`).** A window of its own, one line for each item of Part B,
after the user's sample of 26-12-2026. The browser works out nothing: 0.2 s after a key it asks the server (`/preview`) and shows its totals,
errors and notes. Errors stop saving from the window (`checked` on the PUT; `blocking_errors` of the outputs), notes do not. 1(a), 1(b) and
1(c) are a total or a break-up. Items 4(a) to 6 show this certificate alone; the sheet takes the s.16 deductions once for all employers. An
HRA exemption printed on an imported certificate stands until the rent is filled. The sample's 13 tests are in `tests/test_form16_form.py`.

**Salary: one of three ways per employer (`salary/routes.py`).** "Salary: as per Form 16 / Certificate" is there on a new ITR-1 return; the
detail form or the monthly table is picked instead of it, and s.89A may stand beside any of them. A second way with a figure is an error
(SAL014) with two buttons: keep one, or say which months each covers; the answer is kept with the rows. ITR-2 and ITR-3 need the
break-up, so there a filled Form 16 row is an error with a Move button (SAL015) and an empty one is hidden. What the certificate does not
split arrives in a row "Not split yet": taxable salary stays the same, and SAL016 asks for the parts. The detail form has four groups: Salary Income is always there, Allowances,
Profit in lieu of salary and Perquisites are switched on by their checkbox. Each group has its own columns (`pick(..., columns)`;
perquisites: Value, Recovered, Net value), and the Exemption Section fills itself from the row picked (`section_ref`). Bonus
and arrears are in the Salary Income list since Part C; what was saved under Allowances moves there when it is read, with the same figures.

**The salary screen (Part B, `salary/schedules.py` `SalaryDetail`, `components/ScheduleDrawer.tsx`).** The foot carries the total of each
group and ends at the figure of the Working. Exempt is worked out by the server; a person may type another figure over it (`over()`), with a
reason. It never exceeds the receipt, holds only for the regime it was typed under (`exempt_regime`), shows as OVR001 and is in the change log.
HRA: the working names the figure used (allowance, 40% / 50% of salary, rent above 10%); the "Month-wise" switch opens the table of twelve
months, and only while it is on does that table count. The landlord's name (SAL017) and PAN (SAL007) are asked for above the limit of rent.
"Add to list" (`salary/names.py`, table `SalaryRowName`, `POST /api/computations/<id>/salary-names`) keeps a row name for the whole firm:
the group 17(1), 17(2) or 17(3) must be chosen, and the row is fully taxable.

**The full salary lists (Part C, `computation/picker_catalogue.py`, `salary/schedules.py`).** Every row is offered in both regimes, in order of
the alphabet (House Rent Allowance first), because the amount is taxed in both; the regime decides only the exemption, and the list and the
row say "Not exempt in the new regime". Monthly limits of the allowances (Rule 2BB) are rules of the year (`allow_*` in
`taxrules/seed_data.py`), and `BY_PLACE` ties a place to its limit. `TO_CONFIRM` rows are fully taxable until a CA gives the conditions.
Leave travel is entered as an allowance or as a perquisite, never both. Salary earned abroad asks for the country and the tax paid there;
SAL018 warns while relief u/s 90 to 91 is not claimed, and ITR021 rules out ITR-1. Tests: `tests/test_salary_part_c.py`.

**The calculators outside salary.js (Part D, first half; `salary/calculators.py`).** A working that rests on facts only the CA can check returns
`confirm` (`to_confirm()`): the figure counts, and SAL019 asks until "Confirmed by the CA" is ticked on the row. That covers a car used only
privately or owned by the employee, a loan for a specified disease (only the part repaid by insurance is charged), leave travel (journeys
used, fares, fare limit), the area, defence and transport duty allowances, medical treatment and the employer's transport. A specified
employee (`SalaryDetail.specified`) is worked out from the employer's details and the salary paid in money, less the standard deduction; the
CA's own answer there comes first. `mark_used()` names the figure that was the least. The functions of salary.js and the sale of a property
bought before 23-07-2024 are not built. Tests: `tests/test_salary_part_d.py`.

**Relief u/s 89 (`salary/relief89.py`).** Nobody types a tax. The receipt comes from its row in the salary (or from the family pension);
this year's tax is that of the return itself, with the receipt and once more without it (`engine.what_if`); an earlier year's tax is worked
out by the rates of that year, A.Y. 2020-21 to 2025-26 (`EARLIER_YEARS` in `seed_data.py`), from the total income and the regime entered.
For an older year the claim is refused: "Rates for this year are not loaded". The grid takes any number of years. Gratuity and commuted
pension use the average rate of the three (or two) years before; for compensation the relief is nil until the CA gives the rule.

**80CCD(2) and 80JJAA.** The employer's NPS contribution is entered in the salary, and the deduction takes it from there: one row on the
sheet, one line and one cap for each employer. 80JJAA is 30% of the cost, for a return with business income only, with the Form 10DA number
and the year of employment.

**Buttons beside the errors.** An error can carry the way out (`actions`, made on each run, never stored): the server does it
(`POST /api/computations/<id>/fix`, `fixes.py`), or the form opens with the row begun in it, and nothing is stored until it is saved. A row
that was picked and left empty is an error that names it (ROW001 on the sheet, ROW002 inside a form).

**The working box of a form** is worked out each time the form opens (`services.schedule_payload`), so it always agrees with the sheet. What
`ScheduleData.outputs` keeps is only the mark that a typed figure came from its form.

**One staging layer (`staging.py`).** Every import is read, staged, reviewed and only then committed; a file that cannot be read stops
at the first step. The preparer may drop any figure. After the commit a report names each figure that did not go in, with one of four
reasons (BIFURCATION_MISSING, SOURCE_AMBIGUOUS, ENGINE_OWNED, SHAPE_MISMATCH) and what to do. What a file is, is found out from its
contents. Passwords tried: PAN + date of birth in capitals (Form 16) and small letters (AIS), and the date alone (26AS). Form 16 is
refused for ITR-2 and ITR-3. 26AS is read from its text file, AIS from PDF, CSV, JSON or a pasted table; the TIS is only kept as a document.

**AIS against the computation.** Only income that is lower here than on the AIS is a shortfall. It raises AIS001 and holds back the
e-return (and marking the return filed) until someone records a reason; the reason is asked again if a figure changes. Income that one
source reports in two places (its TDS return and its SFT statement) is counted once, at the larger figure, and the remark says so.
Which category is compared with which row is in `ais_map.py` and is printed under the comparison. The gate is
`services.assert_ereturn_ready`.

**Portal logins.** The password is encrypted with `CAMITRA_CREDENTIAL_KEY` (backend/.env) and never leaves the server: no API, export,
report, log or change history has it (`test_g_the_password_cannot_be_had_back` walks through all of them). Every use is written down
with user, client, time and purpose before the password is opened. No connector to the live portal is shipped, because it asks for an
OTP or captcha and cannot be tried without a real login; without one the download button asks for the files instead. A connector is a class
named in `CAMITRA_PORTAL_CONNECTOR`. `manage.py poll_requests`, run by the Windows task scheduler, then asks for queued documents.

**Bank interest.** One row per account. The savings total feeds 80TTA, or 80TTB for a senior citizen, by itself.

**ITR Info.** What the form asks and the computation does not hold, one set of answers per return. The questions are rows (`itr_field`, by
assessment year and form; `manage.py seed_itr`), so another year is new rows. The yes/no questions that rule out ITR-1 live here and no
longer on the client; what was on the client was copied into the returns. The scope line above the sheet comes from `itr_form`, its limits
from the rate table. The form itself is recommended from the income entered (`computation/forms.py`); the others stay selectable, and
choosing ITR-1 against the recommendation is an error, with the reason.

**Errors and warnings.** For an ITR-1 the e-return is put together at every recalculation and checked against the department's own JSON
schema (`apps/filing/data`) and its published cross-checks (`itr1_rules.py`). Each error has the path, the number of the entry inside a
repeating block, the value, and leads to the box where it is entered. Errors are not stored: they are gone once the field is right.

**Challans.** "Pay this" on the balance and on the advance tax rows carries tax, surcharge, cess, interest u/s 234A / 234B / 234C and the
fee each by itself. The balance tax is split in the proportion of the year's tax, surcharge and cess; what is already paid is taken off as
s.140A(1) says: fee, interest, tax. The fee u/s 234F goes under "Others" on the challan. A demand is paid from the queue after filing
(minor head 400). When the paid challan is recorded (BSR code, date, serial number, amount) the taxes-paid row is filled from it. The
printed sheet lists the particulars; it is not the department's form.

**Filing.** The way of verifying is chosen first (companies: digital signature only; an HUF: through its Karta). `make_ereturn` writes the
ITR-1 file once a reviewer has approved and no error is left. It needs `CAMITRA_SOFTWARE_ID` (SW and 8 digits), which the department gives
to a software maker. The file is uploaded on the portal by a person, and the acknowledgement is recorded here. The section, the interest
and the fee follow the expected filing date (139(1) up to the due date, 139(4) after it). While that date is blank they are worked out as if
the return were filed today, and their rows say "if filed today". After the due date a return without business income cannot be under the old
regime (REG004); the comparison shows it as "not available now". Filing on another day is refused when that changes what is payable, unless
the person says that the return went in as it stands. A self-assessment challan needs its BSR code and serial number (SAT001).

**After filing.** Every state is a row with its date; none is changed. An intimation u/s 143(1) or a notice is entered with its figure and
PDF, the difference with the return is worked out, and only the routes that fit it are offered: 154 by CPC or the Assessing Officer,
139(5), 139(8A), a discarded return, or paying the demand. A return processed with no demand or refund closes itself. Alerts carry the figure ("CPC
raised a demand of Rs 540 on ...") and are e-mailed if `CAMITRA_ALERT_FROM` and `CAMITRA_MAIL_*` are set. `manage.py poll_filings`, once a
day from the task scheduler, asks the portal through the connector and sends the waiting alerts; without a connector statuses are entered by hand.

**Settings.** Installation, firm, client, return: the narrowest one that is set holds (`apps/practice/settings.py`). Interest u/s 234A,
234B and 234C on or off, and the rounding, at all four; the regime and the way of verifying a new return starts with, down to the client.
Where a return differs from the firm, its head and the row itself say so with the scope, the row shows what the interest would be, and
SET001 puts it before the reviewer. The firm's are changed by a reviewer or partner, the installation's by the administrator. An approved
return keeps the settings it was approved with.

**Changes.** Every edit of a return in words: row path, old, new, who, when; filtered by person, by day, or since the last review; also as
a file for Excel. It is read from the audit log, so nothing is recorded twice and deleted rows are still named.

**Pipeline.** Ten phases from "Not started" to "Closed", each with an owner and the date it was entered, longest first. Up to "Reviewed" it
follows what people do (first figure, sent for review, approved) plus "Awaiting client", which a person sets with what is missing. From
"Filed" on it follows the status history of the queue after filing, never a manual mark.

**Last year's data (`rollover.py`).** "Carry forward" lays out employers, banks, properties, deductors, the answers of ITR Info, losses and
credit by year of origin, and the regime with its option; the preparer drops or corrects lines, and only the commit begins the return.
Amounts are not copied. Lapsed losses are shown, already left out, with the reason. Last year's yes/no answers are marked until the client
has confirmed them (ITR019). The next year needs its own rates, sheet and forms first: until then the list can be read, not committed.

**Regime option.** The form a regime rests on (10-IC, 10-IEA), its date, acknowledgement number and first year. Which regime needs which
form, and whether the option is final, are rate-table rows (`regime_form`, `regime_form_business`, `regime_option_final`). A final option
fixes the regime of every later year.

**Search and "Where do I enter this?" (`finder.py`).** Ctrl+F searches names, amounts, the insides of the forms and ITR Info, folded or
not, and goes there; what this return does not have is listed with the reason. The reverse lookup works on the section table: every row
and option has a section (`section_seed.py`), and a section has the words people use for it (`SECTION_WORDS`). The same page shows what
every drop-down holds, with the sections, without opening a return.

**Form 16 import.** pdfplumber reads every word with its position; words are grouped into lines and each field is
found by its printed label (e.g. "section 17(1)"), taking the right-most amount after the label (or the line below if
the label wraps). Section numbers inside labels are not mistaken for figures. Confidence per field: 0.97 label and
figure on one line, 0.85 next line, 0.75 fallback label, -0.15 if not a TRACES layout, at most 0.60 by OCR; the
cross-checks 1(d) = a+b+c, 3 = 1(d) - 2(h) and 6 = 3 + 1(e) - 5 lift passing figures to 0.95 and drop failing ones to
0.55. Every field arrives ticked, whatever its confidence; a person unticks or leaves out what is wrong, and nothing is saved before Commit. The
commit writes the "Salary: as per Form 16" row (source F16) into the employer block with the same TAN (or an empty / new block). On ITR-2 and
ITR-3 the figures go on from there into "Salaries, allowances and perquisites": the lines of the Form 12BA (`parser.read_perquisites`) as
perquisites, the rest as "not split yet" (SAL016). The commit also fills
the deductions of Chapter VI-A, attaches the PDF, records the employer's regime, and never changes the filing regime.

**Validation, documents and audit.** Every recalculation runs the rules; each finding has a fingerprint, so it is
resolved automatically when the figure is fixed and reopened if it comes back. Errors block approval and cannot be
dismissed. Warnings are questions and hold nothing back: each is dismissed by itself, by a named user with a reason, and stays in the
list struck through; whoever approves with warnings open is shown them first, and the log keeps it. The exception is AIS001. A finding that a document would settle can be
turned into a document request, which an upload of that type fulfils. Every field change on every model is written to
the audit log, which PostgreSQL itself refuses to update or delete (trigger). Approval is maker-checker: the preparer
cannot approve their own computation, and a filed computation keeps a frozen snapshot of its totals.

### What is read once (`apps/core/reading.py`)

- `law(key, make)`: the law tables (rates, limits, rows of the sheet, forms, due dates) are read once in a request. Nothing is kept for the next request, and saving a law table drops what is kept, so a changed rate holds at once. What it returns is shared: read it, do not change it.
- `with reading(): once(key, make)`: the same for entries, only around code that changes nothing.
- A new page with a list: load what belongs to each line together with the list (`select_related`, `prefetch_related`, or one query for all of them), never one by one. `tests/test_speed.py` holds this for the change log and the yearly GST list.

## GST (Stages 0G to 7G)

"GST" in the menu lists every GSTIN; one opens on its return screen. Income tax is not touched by any of it. GSTR-1, IFF, GSTR-1A, GSTR-3B
and GSTR-9 go the whole way to the portal and back. GSTR-9C goes through GSTN's offline utility (see below). CMP-08 and GSTR-4 are filed on the portal, and
"Record as filed" notes the date and ARN.

**GSTR-9 (`annual.py`, `yearend.py`)** is on the "Annual" tab of the year. It is not the sum of twelve months. A document belongs to the year of its own date:
- one of this year that was declared in next year's returns of April to October, filed up to 30 November, is found and listed under "Transactions of the year
  declared in the returns of Apr-Oct". A person confirms each. They go into tables 10 and 11 and their tax into table 14; nothing is filed before;
- one of the year before that is in this year's returns is left out of items 4 to 7 and named;
- what is in no return is entered under "Adjustments…", with its date. A date of another year is refused.

Where filed returns are kept here, items 4 and 5 cannot be typed over. Where none is kept, or before 2021, they are typed or fetched. Figures from the portal
are pink and closed; "Convert to input" opens one, marks it and is in the change log. Once the return is filed, its figures stay as they were filed.

**What a year's form looks like is data:** `gst_form_year`, `gst_form_schedule` and `gst_form_line` say by financial year which schedules and rows exist, which
are optional, and into which row an optional one goes that is not entered. "Want to enter optional items?" is the one switch.

**GSTR-9C** opens when GSTR-9 is recorded as filed. Rows stand together by meaning (additions, deductions); "9C Ref." has the number of the form. A difference
is declared with its reason and never has to be zero. "Itemise 5B to 5N" or "everything in 5O" is kept for the firm's next one. Until FY 2019-20 an auditor
signs and the taxpayer files, each with a certificate; from FY 2020-21 there is no auditor. The PAN in a DSC (public part, .cer) is compared with the declared
one before the upload; a private key is refused. Balance sheet and profit and loss statement are PDF or JPEG, at most two files of 5 MB each. As nothing can
be changed after filing, what is missing BLOCKS the upload.

**The chain.** GSTR-9 filed -> GSTR-9C -> DRC-03 with the tax that is still to be paid. "Annual returns" on the GST page shows every GSTIN of the firm with its
three steps and what holds each one up. The year against GSTR-2A and against GSTR-2B are two schedules of GSTR-9, with the matching of the monthly page.

**GSTR-4** has B2B, unregistered, import of services and the outward supplies by rate, with the turnover of the year before.

**The way of a return (`lifecycle.py`).** Nine states, from "Data entered" to "Completed", and one button whose label is the next step: Validate, Upload
(GSTR-3B: Save), Enter the portal's answer / Check status, Generate summary, Mark ready to file (a reviewer or partner), e-Pay, Set-off, File, Attach the
filed return. Any change of the data sets the return back to "Data entered". The state is changed in `lifecycle.py` only.

**With and without a connection.** With a GSP the software sends, `poll_gst` and an open screen ask for the answer. Without one ("by hand") the file is made
here, a person uploads it on the portal and enters the reference id, the status and the error report as the portal gives it (zip). Both ways have the same
states, the same history and the same lock.

**Checks before anything is sent (`validate.py`).** Every row again, a document number that another period of the GSTIN has too (with the return it was
filed in), amendments, the set-off. What is found is kept as a record and opened.

**Uploads.** One line for each attempt, with reference, status, steps and error report; there is no field for "the latest status". While an answer is
outstanding the return is read-only. The error report has three states: failed, asked for, ready; then it is unpacked and opened, row by row.
GSTR-1 goes row by row (only what is new, changed or to be deleted), GSTR-3B replaces what the portal has. `gst_filing_rule` says which, by form and date.

**Nothing is destroyed without a record (`kept.py`).** Deleted rows, rows the portal confirmed as deleted, a reset, failed checks: what was there is stored
first, cannot be changed afterwards and can be opened as Excel. A row the portal has is only marked for deletion; it goes when the portal says so.

**Reset of GSTR-1.** Refused until what the portal holds, e-invoices included, is stored here (fetched, or the JSON file downloaded from the portal). The
reset itself is made on the portal by the person. Then the rows here stay as "not sent", or are cleared.

**The point of no return** is a row of `gst_filing_rule`, with the portal's words: filing for GSTR-1, IFF and GSTR-1A, set-off for GSTR-3B and GSTR-9,
always for GSTR-9C. The warning has to be ticked at that step.

**Amendments (`amend.py`).** A filed row is never changed; the amendment is a row of its own that restates the whole document and points to the filed one.
"Choose schedules" shows two more columns at the end of a table. A document is found by Original No. and Date, B2C (others) by Original Period and State.
All rates of the original come in by themselves. A rate that is left out, or one half of a correction of a document filed in the wrong table, BLOCKS
filing. A document is amended once, ever. In the totals an amendment counts with the difference.

**GSTR-1A** is the same for the GSTR-1 of its own period (and the IFF of its quarter): what was left out is entered as new, what was wrong is restated. It
opens when GSTR-1 is filed and closes with GSTR-3B, is filed once, never empty, and cannot change the GSTIN of a customer. GSTR-3B can neither be set off nor
filed while a GSTR-1A of the period has rows and is not filed. GSTR-3B says by how much it changes table 3.1; that is adjusted by hand.

**Payments (`pay.py`).** A challan (PMT-06, DRC-03) takes over tax, interest and fee for each kind of tax from the return. The CPIN, bank reference, date and
amount of the paid challan are entered once; the row "taxes paid" of the return is filled from it.

**What comes back.** The ARN and the PDF of the filed return are kept with the return. "Keep a PDF of every filed return?" is a setting, on unless
changed: the return is not "Completed" before the PDF is attached. A person downloads it from the portal; the software does not fetch it.

**Masters first.** Goods and services, customers and suppliers belong to a client. A GSTIN is checked once, there. In an invoice the customer
gives GSTIN and state; the state gives IGST or equal halves of Central and State Tax. The one exception is declared on the row, "IGST applicable
despite Supplier and Recipient located in same State", and stored. Goods bring HSN, unit and rate, and the HSN summary adds up by itself.

**One invoice, several rates**: the same Invoice No. again fills everything except rate, taxable value, tax and cess.

**GSTR-3B takes figures from GSTR-1 only once that is recorded as filed**, and only if asked to. The set-off is a plan, computed here and never sent:
whole rupees, except interest. Interest u/s 50(1) runs on the part paid in cash after the due date.

**Which screen a GSTIN gets follows from the day.** A composition taxpayer has four rows (opting out, CMP-08, its quarters, what is pending) and
GSTR-4 for the year; the limit on services is worked out from last year's turnover and warned about on the return. Under QRMP the first two
months have IFF (optional) and PMT-06, both methods side by side with their interest; the return is in the third month.

**Columns.** "Whether IGST / Cess / Reverse Charge is applicable?" is set for the installation, firm, client or one return, and the screen says which holds.
A column with an amount in it is never hidden.

**Keys**: F11 or Enter opens a schedule, F12 or Esc closes it, on the income tax sheet too.

**Long tables.** From 150 rows only those near the screen are drawn (`useNear.ts`), so that typing stays quick; Ctrl+F of the browser
then finds only what is drawn. Tried with 1,000 invoices.

**One client, several GSTINs.** A GSTIN is checked (check character, PAN of the client) and files by itself. What it is (regular,
composition ...) and how often it files (monthly, QRMP) are spans of days: a new one closes the old one the day before, and the database
refuses two on one day. A return of an earlier period is therefore made under what held then.

**Periods** are ranges with a type. A quarterly GSTR-1 for Oct-Dec is entered against December; October and November get a payment
(PMT-06) and no GSTR-3B. Which form exists for whom, and when it is due, are rows of `gst_form_rule`; a date the government moves
goes into `gst_due_date`.

**Figures by date.** `gst_rate_param` has no rate per year but per first day, because GST figures change within a year. A change is one
new row, in the admin site or in `seed_data.py`. `rules.value(name, day)` and `rules.for_year(name, "2025-26")` read them.

**Imports.** "Import..." beside a form, "Excel" inside each table. Every source goes the same way: read, assign the columns (Tally registers only),
check the lines in a table that works like a spreadsheet, take in, report. Nothing goes into the return before the last step, and the table cannot be
exported: what is changed in it is in the log ("What was changed"). The two groups are named after whose word it is:
"Import from a file" (a file the firm has) and "Fetch what the portal holds". Without a provider the second takes the file downloaded from the portal.

| Form | From a file | What the portal holds |
| --- | --- | --- |
| GSTR-1, IFF | Tally sales register, Tally GSTR-1 JSON, GSTR-1 JSON, Excel | GSTR-1 JSON |
| GSTR-4 | Tally purchase register, Excel | GSTR-4A Excel of the four quarters |
| GSTR-2B, GSTR-2A (year) | | JSON |
| GSTR-9 | | JSON, and its HSN summary as a second request |
| Purchases in the books | Tally purchase register, or typed into three sheets (B2B, B2B-RC, Dr / Cr notes) | |

**A Tally register is assigned once.** Each column gets a destination and a rate; what is only guessed from a name has to be agreed to. It is kept for the
client as a version in `ledger_map`, the same table as the ledgers of income tax, and offered for the next month. A new ledger makes the next version.
A register without a GSTIN column is refused before that, with the Tally setting to change. Exempted, nil-rated and non-GST sales have the rate NA, not 0.

**Reverse Charge, Supply Type, State of supply and Cess are never inferred** from a register. They are asked for. "Fill in the usual values" fills what is
ordinary, only when pressed, and leaves blank what has two answers. **Each line finds its own table**: B2B, B2CL, B2C (others), exports, SEZ, exempt.

**Formulas.** Where lines are added up, the cell holds `=ROWS()` or `=R1+R3-R9`: records of the document, with + - * / and brackets. The records stay beside
it as they came. Credit notes, debit notes and amendments of GSTR-4A are not taken off by the software: they are reported until a formula names them.

**The same file twice does not double anything.** The same rows are skipped, those with other figures stay and are reported. "Overwrite" replaces them, after a
list of exactly what is replaced. New rows are written together (`PortalRow.enter`), with the same checks and the same log as one by one.

**E-invoicing** has a first day in the GSTIN details. From then on, entering or importing sales asks to fetch what the portal holds first. After an upload the
portal is read again by itself, and an IRN it took off is shown as gone. **"See what changed"** on the return lists what was sent and then changed,
with the figure on the portal and the one here.

**GSTR-2B vs Books.** GSTR-2B on the return has one button: "Download GSTR-2B" until it is there, "Reconcile" from then on. A purchase and an entry of
GSTR-2B are the same if GSTIN, invoice number and date are; "Ignore Tax difference up to Rs." (installation, firm, client or return; 1 unless set) says which
difference in an amount is nothing. If one of the three is only written differently and nothing else fits, the two are put together under Partially
Matched, with what differs; "Not the same invoice" takes them apart. What is compared with what is listed on the page itself, from `matching.COMPARED`.

**ITC Availability** is Yes, No or Pending, or an amount for a part. Blank counts for a row of the books and does not count for a row that is only in
GSTR-2B. A decision belongs to the document (GSTIN, number, date), so fetching or importing again changes figures and keeps decisions. Pending rows come
over into the next period once, when it is opened for the first time, and keep the period they are pending since. "Complete" puts the result into GSTR-3B, and it follows every later
change until GSTR-3B is recorded as filed; then the reconciliation is frozen.

**Before filing.** "GSTR-1, 2B & 3B comparison" shows both differences the department sends notices for (DRC-01B, DRC-01C). They are also in the list on
the return and in the window "Record as filed". GSTR-2B never changes after it was made: what a supplier declares later is only in GSTR-2A. "Only in
GSTR-2A" (year screen) lists it once GSTR-2A of the year is fetched.

**Room for IMS.** A row can carry an action taken before GSTR-2B and its date (`upstream_action`, `upstream_action_on`). The Invoice Management System
(Part F) fills them.

**What the portal has.** Every row knows whether it was sent. Then the columns that identify it are locked (each table names its own),
a changed value marks it "to send again", and a deletion waits for the portal. This is decided in `save()` of the row, so an import
cannot go round it. White: only here. Yellow: on the portal. Pink: worked out by the portal; read-only until "convert to input".

**While the portal checks an upload, the return is locked**, with the reason and the address to ask again. Every request has its history.
`manage.py poll_gst` asks by itself: put it in the Windows task scheduler every 5 minutes, or leave `manage.py poll_gst --watch` running.
It never causes a one-time password to be sent to a client.

**Ways to the portal.** The GST Suvidha Provider (GSP) is the one meant to be used: four values in `backend/.env`. Its adapter was tried
only against a stand-in in the tests, not with a real provider. The direct way with a captcha has its place in the code but no
connection; the two browser ways are not built. The way is set per installation, firm, client or return, and per form.

**Logins** belong to one GSTIN on one portal. They are encrypted with the same key as the income tax ones, never given back, and each use
is logged with person, period, purpose and outcome. When a captcha or a one-time password is needed, the work waits and goes on once
somebody has typed it.

### The working screen (Stage 6G, Part B)

**Home page (`home.py`, `/gst/<id>/home`).** Year, kind of taxpayer, GSTIN, legal name, mobile number, the tick-box "GSTR-1, 3B - Quarterly
Return & Monthly Payment", the forms of the year with how many are filed, and the lists of goods, customers and suppliers. Nothing is kept
twice: the mobile number is that of the client, the tick-box changes the filing scheme of the GSTIN from the quarter that is chosen beside it.

**The month (`screens.py`).** GSTR-3B, GSTR-1 (or IFF), GSTR-1A as a tick-box, GSTR-2B with its three lines of purchases, and last "Footnotes /
Pending issues". Each line has its amounts, "…" and the filing stage: not sent, partly sent, on the portal, changed since, filed. The stage
is worked out from the rows and is not kept. At first only B2B, HSN and Documents show; "{Click here to select items}" adds the others. A
table with rows cannot be taken off the screen.

**The sales of GSTR-3B from April 2026** come from GSTR-1, GSTR-1A and IFF by themselves (row `sales_fill_summary` of `gst_rate_param`; the day is
data, not code). What is entered and not filed yet counts as well, and the table says so; such a GSTR-3B cannot be checked for upload until those
are filed. Once it is checked or filed it keeps its figures. Before April 2026 the question is asked as before.

**Undo and Redo (`undo.py`, table `gst_edit_step`).** Step by step for each table and person, for a day. A step is refused when somebody else changed
the row since, when an import went over it, or when it went to the portal in between. Taking back is a change like any other: the record of changes
has both. The purchases against GSTR-2B have their own undo in the browser, for the answers of the step that is open.

**Excel of a form with fixed rows (`form_excel.py`).** Out with the figures or empty; back in, each figure that would change is shown with the old one
before anything is entered, and all of them are one step to undo. A file of another GSTIN, table or period is refused. The purchases of a step go
out as they stand on the screen (`recon_screen.workbook`).

**Footnotes and pending issues (`remarks.py`, table `gst_remark`).** Numbered for each period; a number is not used again. A pending issue is cleared,
with who and when, and can be opened again. A cleared one cannot be changed or deleted.

### The tables of GSTR-3B (Stage 6G, Part C)

**What can be typed (`figures.py`).** Every form lists its cells; a cell that is not in the list is blank on the screen and refused by the API. Totals
and worked-out cells are refused as well. Table 3.1 has a "Total Tax" column. "ITC Reversed" has one row for rules 38, 42, 43 and s.17(5), as
the portal has; the two rows of before were added together by migration `gst.0012`.

**Inter-state supplies (`grid.py`, `figures._states`).** Three blocks: to unregistered persons, to composition taxable persons, to UIN holders. The
kind comes from "Registered as" in the list of customers. A UIN is accepted there; its last character is not checked. What is sent from November
2025 comes from GSTR-1, GSTR-1A and IFF alone (Stage 7G below).

**Set-off (`setoff.py`, `figures.set_off`).** The use of the credit with the least cash is proposed. IGST credit goes first and has to be used up before
the others; Central credit never pays State tax, nor the other way round; reverse-charge tax is paid in cash. A split that breaks one of these is
refused with the reason. The cash available is kept by kind: tax, interest, late fee.

**"Change..." on a worked-out cell (`figures.change`, POST `{change, reason}`).** For the current ITC, the outward tax payable, the negative liability and the
use of the credit. A reason is needed and goes into the record of changes. "Back to what is worked out" removes the change. Net tax payable
and the tax paid in cash are sums of these and are not changed themselves. A locked return has no "Change...".

**Before filing (`carried.py`).** Tax below zero in an earlier month is taken off the tax of the next ones. The set-off and the filing are refused
when more ITC is reclaimed than was reversed, when more reverse-charge ITC is taken than tax was paid, or when the return is more than three
years past its due date. The balance of the two statements before this return is typed as the portal shows it, or comes from the return
before if that was checked here. From February 2026 the screen reminds of the tab "Tax Liability Breakup" on the portal.

### The tables of GSTR-1 (Stage 6G, Part D)

**HSN-wise summary (`hsn.py`).** Two blocks from May 2025, "Registered Supplies" and "Unregistered Supplies / Exports"; before that one. A line is
made from the invoices whose goods or service is chosen, and is grey: it is changed in the invoice. Under each block stands the taxable value of its
tables, that of the summary and the difference for each rate; what is missing is entered there ("Add it here"). "HSN status" says for every line
whether the portal will take it (in the list of the GST network, enough digits, unit). One that is not valid stops the upload.

**Documents issued (`series.py`).** The series are read from the numbers of the return and entered with "Use it". Numbers that are missing in a series,
outside every series or in two of them are named. From May 2025 a return with sales and nothing in this table cannot be checked for upload.

**Credit and debit notes (`links.py`).** "Against Invoice No." offers the invoices of that customer, of earlier returns too. The link stays here: the
portal has no field for it. A note above its invoice, or dated before it, is a warning.

**Amendments.** Nine tick-boxes, one for each table; the old ticks were carried over by migration `gst.0013`. A tick shows the columns of the original
at the end of its own table only, and "Amend a filed one..." offers what was filed in that table. The windows for amendments and for the
tables each change their own half of the list.

**What goes to the portal as a whole (`whole.py`).** Tables 12 and 13 are sent complete each time, with the lines made from the invoices. Until this
part those lines were on the screen but not in the file. What was sent is kept with the request, so that a later change is seen.

### Purchases and the reconciliation (Stage 6G, Part E)

**B2B and B2B RC (`recon_screen.py`).** One screen for both, with the four steps and "Next". The columns stand in the order of the brief, with Total tax,
Remarks, Mismatch Reason and Origin; the first three stay while the rest is scrolled (on a narrow screen only the first). "Others" has a list: all
2B, the revised purchase register, all books, ITC pending, all rows. A remark belongs to the document, like its answer.

**Credit and debit notes** have a table of their own without the steps. They are still counted, and found, in the four steps as well.

**Reverse charge (`intake/typed.py`).** The sheet B2B refuses an invoice that GSTR-2B has under reverse charge, and a rate without tax; both are sent to
the sheet B2B-RC. A register that is imported gets "Yes" where GSTR-2B says so, and a warning where a rate has no tax.

**Pending rows (`reconcile.py`).** They come once. A row that is left pending after the next period was opened is announced there and comes with "Import
pending rows from previous month". A row that is decided in its first period goes from the later ones at once, so that no credit is taken twice.

### Invoice Management System (Stage 6G, Part F)

Marked "CA to confirm" on the page. Open it with the button at GSTR-2B on the monthly screen.

**Received (`ims.py`, `ims_screen.py`).** The documents the suppliers reported, each with Accept, Reject, Pending or No action. No action counts as accepted
when GSTR-2B is made. A bill of entry cannot be rejected. A credit note can wait for one tax period, an invoice until the limit of s.16(4). Reverse-charge
documents are not in IMS. "Accept what matches the books" answers only the rows the reconciliation calls Matched, and only on that click.

**Accepting a credit note** asks how much ITC is given back: all, a part with a remark, or none.

**GSTR-2B out of date.** An answer given after GSTR-2B was made marks it out of date. GSTR-3B is stopped until it is taken in again.

**Issued (`ims_issued.py`).** What customers did to the client's documents. A rejected credit note is added back to 3.1 of GSTR-3B and shown there.

**Files (`intake/ims_json.py`, `ims_file.py`).** The list comes from a file or, with a GSP, from the portal. The answers go out as a file. Nothing is filed
from here.

### The annual screen and the menu "Forms" (Stage 6G, Part G)

**Annual.** The month picker on "Annual" shows the list of the year's data, GSTR-9, GSTR-9C, and the two yearly reconciliations with a line each for B2B,
B2B RC and Credit / Debit notes (`annual_recon.py`). Only the tables of GSTR-2A have the column Tax Rate. While the year is not over, GSTR-9 says "Annual
return filing is not yet started for current Financial Year".

**The year's data (`yearbook.py`).** Every GSTR-1, GSTR-3B, 2A and 2B of the year: here or not, filed or not. With a GSP they are fetched one after the
other. Without one, each file is downloaded on the portal and imported.

**Forms (`menu.py`).** One menu for the GSTIN and the period on the screen. An item that cannot be used stays in the list and says why. The steps are those
of the return screen (`lifecycle.py`); nothing is done a second way.

**Copies on paper (`paper.py`, `paper_files.py`).** GSTR-1, GSTR-3B, the annual returns, the annual summary, the tax liability breakup, the data as per
GSTR-1 and 2B, Table 8A. Each can be printed, saved as PDF by the browser, or downloaded for Excel and Word. They are for reading, not for the portal.

**Forms filled in on the portal (`tasks.py`).** TDS & TCS credit, ITC-01, ITC-04, GSTR-10, and the replies to DRC-01B and DRC-01C are tasks: client,
period, due date, status, ARN, documents. The forms themselves are not built. The list of the whole firm is at GST > Forms on the portal.

**Table layouts.** A fixed row of GSTR-3B can name the dated rule it depends on (`figures.rows_of`), like the tables of GSTR-1. The rules proposed from the
return of April 2027 are not built: they are proposals.

### The format of the GST screens (Stage 7G)

The brief is `reference/gst-pack/STAGE-7G-PROMPT.txt`, what was built and tested is in `PROGRESS.md` beside it. Where it differs from the parts above, it wins.

**The server says what a screen looks like, the browser draws it.** `mainrows.py` has the rows of the monthly and annual screen (three columns:
Particulars, Value, Return filing stage), `menu.py` the menu bar, the menus under the icons and "Forms", `preferences.py` the settings and what one person has
switched on (`View > Show tax columns`).

**Dropdowns (`lists.py`, `seed_lists.py`, table `gst_list_item`).** Every list DD-01 to DD-44: text, order, the code of the portal, valid from and to, and where
it comes from (S seen, V video, L law or portal, A asked and still provisional). Change one in the administration (`/admin/gst/gstlistitem/`); `seed_gst`
leaves changed entries alone. A value outside the list is refused in the cell, in a paste from Excel and by the API (`not_in_list`). `CellList.tsx` is the only
dropdown of the GST tables.

**Windows (`GstWindow.tsx`).** Every table opens over the main screen with the same toolbar, one empty row at the end of each block, the note and OK. `CellGrid.tsx`
draws tables whose rows are typed, `FixedRows.tsx` those with fixed rows, `GstPurchases.tsx` and `GstYearly.tsx` the purchases. Rows are pasted from Excel through
`pasting.py`: it says first what would be entered, then enters all of it or nothing.

**Purchases (`purchases.py`).** They can be typed before GSTR-2B is there, with the answer "ITC Availability" and the remarks; both go over to the reconciliation
when it is (`reconcile.work`).

**Table 3.2 of GSTR-3B** can be typed in every period. From November 2025 the upload carries only what GSTR-1 gives; a typed figure that differs is a warning.

**A figure of the portal (pink)** is changed only by "Change..." with a reason, in every form.

### GST points for the CA to confirm (`apps/gst/seed_data.py`)

1. B2C Large limit: Rs 2,50,000 until 31-07-2024 and Rs 1,00,000 from 01-08-2024 (Notification 12/2024-CT). The corrected brief of 27-12-2026 says the same.
2. Rates of tax: 40% added from 22-09-2025. 0.1, 1, 1.5, 6 and 7.5 are in the list with no checked first day. 12% and 28% are still accepted, with a
   warning on documents dated from 22-09-2025: only a few notified items keep them, and which ones is for the CA to say. The rate goes by the date of the
   invoice, so an old invoice amended later keeps its old rate.
3. Fixed sum of PMT-06: 35% after a quarterly return, 100% of last month's cash tax after a monthly one.
4. An uploaded invoice's date is locked, as in the brief. Winman lets it be changed and locks the customer's name.
5. GSTR-3B: table 3.1 cannot be changed from July 2025 and table 3.2 from November 2025.
6. Due dates: GSTR-1 11th (QRMP 13th), GSTR-3B 20th (QRMP 22nd or 24th by state), CMP-08 18th, GSTR-9 and 9C 31 December, GSTR-4 30 June from
   FY 2024-25. Extensions that were granted are not entered.
7. GSTR-9 is needed above Rs 2 crore and GSTR-9C above Rs 5 crore of turnover, for every year since FY 2021-22.
8. Dadra and Nagar Haveli and Daman and Diu are one state (26) from 01-08-2020, Ladakh (38) from 01-01-2020.
9. Which forms the GSP covers has to be asked of the provider.
10. Sales on which the customer pays the tax (GSTR-1, table 4B) go into table 3.1(a) of GSTR-3B with their value and without tax.
11. In the HSN summary by kind of customer (from May 2025) exports are counted with the unregistered.
12. Credit is used in the order of s.49A, 49B and rule 88A: IGST first and fully, then each tax for its own kind. Central and State credit may pay IGST in
    any split; the one with the least cash is proposed.
13. Interest is divided by 365 days in leap years too. Money that was in the cash ledger since the due date bears none (rule 88B(1), proviso, from 10-07-2024). The
    brief has it from January 2026, which is when the portal began to work it out so; the date of the rule was kept. The portal's own interest can be typed
    beside ours and the difference is shown; the portal's is the final one.
14. The fixed sum of PMT-06 is rounded up to the rupee. Interest on a self-assessed shortfall runs until the quarter's GSTR-3B is due.
15. Table 14 of GSTR-1 (supplies through an e-commerce operator) and its amendments are there from January 2024. Sales u/s 52 stay in B2B, B2CL and B2C
    as well and are not counted twice; sales u/s 9(5) are entered there only and go to 3.1.1(ii) of GSTR-3B. The names of the fields in the portal's file
    are not from an official layout: try one upload first. Table 15, for a client that is the operator itself, is not included.
16. The B2C Large limit of an import goes by the date of the invoice, and only sales to another state are B2C Large. The brief names neither.
17. Round off is put into the taxable value of the largest rate of the invoice, as in the brief. The tax is not worked out again for it.
18. Purchases without a GSTIN and exempted purchases of a register are not taken into the table of purchases; the report counts them.
19. In GSTR-4A nothing is netted. The preparer decides which note or amendment changes which figure.
20. The readers of Tally registers, Tally JSON, GSTR-4A, GSTR-1, 2A, 2B and GSTR-9 follow the published layouts. None was tried on a real file yet:
    try one of each before relying on it.
21. Credit that is not taken (No, Pending) is left out of table 4(A) of GSTR-3B. Circular 170/02/2022 wants all credit of GSTR-2B in 4(A) and what is
    not taken reversed in 4(B)(2), and reclaimed later through 4(A)(5) and 4(D)(1). The software does not enter that by itself.
22. A purchase that is only in the books counts while ITC Availability is blank, as the brief wants, though rule 36(4) does not allow it yet. The page
    says so on the row, and the comparison flags it as DRC-01C.
23. "Ignore Tax difference" is held against each amount by itself, the taxable value too. A different state of supply or reverse charge is a mismatch in
    the details.
24. An amended entry (B2BA, CDNRA) in GSTR-2B takes the place of the first one if both are in the same statement.
25. The comparison flags every difference above the ignored amount. From which amount the department really sends DRC-01B or DRC-01C is not built in.
26. Net ITC goes into GSTR-3B with paise where the invoices have paise.
27. An upload of GSTR-1 or IFF adds, changes or deletes single rows and leaves the others on the portal; only GSTR-3B and GSTR-9 replace what is saved.
    The brief says "replaces" for every form.
28. The files for the portal (`adapters/gstn_json.py`) follow the published layout and were not tried on the portal yet. Try one small return first.
29. The words at the filing of GSTR-1, IFF and GSTR-1A are our own; those at the set-off are the portal's, from the brief.
30. B2C (others): a second amendment of the same state and period is warned about, not refused. For documents it is refused.
31. The revised date of an amended document may not be later than the end of the month of the original.
32. An amendment whose original is not kept here is allowed with a warning: nobody can check then that it is complete.
33. A document in the wrong table: an amendment with the value 0 where it was filed, and a new entry in the right table with the same number.
34. A challan is rounded up to whole rupees. Cash is counted for tax first, then interest, then the late fee.
35. GSTR-1A: for tax periods from July 2024. All tables of GSTR-1 are offered in it. An invoice amended in it counts as amended for good, so GSTR-1 of a
    later period refuses it.
36. GSTR-1 as amended by GSTR-1A is held against GSTR-3B in the DRC-01B comparison (rule 88C).
37. The window for tables 10 to 14 is April to October, filed up to 30 November, from FY 2021-22. For FY 2017-18 it is 12 months, for FY 2018-19 to 2020-21
    April to September. The dates for FY 2019-20 and 2020-21 are presumed.
38. Optional tables and rows of GSTR-9 follow the yearly notifications up to 05/2026-CT (FY 2025-26). Sources disagree on 5F (non-GST supply): from FY 2021-22
    it is not optional here.
39. Row 5G of GSTR-9C (turnover April to June 2017) is there for FY 2017-18 only, as the brief says. The ICAI guide has it for FY 2018-19 too.
40. GSTR-9C, table 9: the row for the 40% rate (from 22-09-2025) has a number that was not found in a published form.
41. GSTR-9C, 9Q (tax paid as per GSTR-9) is the tax payable of table 9 plus the difference of tables 10 and 11, without interest and late fee.
42. No file is made for GSTR-9C, because its JSON layout is not published. Its figures are kept as a record to be entered in GSTN's offline utility, which makes
    the file; signing and uploading are done there and on the portal.
43. The file for GSTR-9 and the reader of the portal's GSTR-9 were not tried on the portal yet.
44. A HSN code that is too short is a warning in GSTR-9, not a refusal: the yearly summary does not say which sales went to consumers.
45. Tax paid is taken from the GSTR-3B kept here. If one of the year is missing, table 9 is called "not known", and it is not counted as still to be paid.
46. Whether GSTR-9 and 9C are needed goes by the aggregate turnover (Rs 2 crore, Rs 5 crore) read from the portal. Without it, the preparer says so.
47. DRC-03 is offered for tax by head. Interest is not worked out for it, and what table 16 has without a head is named to be added by hand.
48. Negative liability is carried from 01-09-2024, only for sales below zero that were typed into GSTR-3B. A month whose credit notes are more than its sales
    comes over from GSTR-1 as zero.
49. The two statements (ITC reversed and reclaimed, from 01-08-2023; reverse-charge tax and ITC, from 01-08-2024) stop the filing here. By the advisory of
    29-12-2025 the portal warns today and is to refuse "shortly"; it names no day.
50. The limit of three years (s.39(11), from 01-10-2023) is held against GSTR-3B only. The law has it for GSTR-1, GSTR-4 and GSTR-9 too.
51. The tab "Tax Liability Breakup" is reminded of from February 2026 (advisory of 16-03-2026).
52. As 4(B)(1) of GSTR-3B is one row now, table 7 of GSTR-9 gets the whole of it in 7C with a warning. The preparer splits it between rules 38, 42, 43 and s.17(5).
53. Tax paid in table 9 of GSTR-9 does not count negative liability that was used in the year.
54. Table 15 of GSTR-1, for a client who is the e-commerce operator, is not built. Which details of the suppliers are needed is for the CA to say.
55. The number of digits of the HSN code is asked of sales to consumers too. Up to Rs 5 crore of turnover the law leaves them free there.
56. A code that is not in our copy of the list of HSN codes (27-12-2026) stops the upload. If the portal knows it, the list has to be renewed.
57. Documents issued is needed from May 2025 in GSTR-1 when there are sales. In GSTR-1A its absence is a warning only.
58. Tables 12 and 13 are sent as a whole, and one that was emptied is sent as deleted. This was not tried on the portal yet.
59. "Revised Purchase register" is our reading, as the brief only names it: the books of the period with every correction, and the invoices that are only in
    GSTR-2B and were set to Yes. A purchase of an earlier period that is still pending is not in it.
60. The table of notes keeps the column ITC Availability, which the brief does not list. Without it a note could not be left pending or refused.
61. A register that says "No" under Reverse Charge for a purchase with a rate and no tax is taken in with a warning. Typing it into B2B is refused.
62. The Invoice Management System (Part F) is built from the portal's advisories and manual, not from a Winman screen. All of it needs a CA's approval.
63. Its six rule rows and their dates: IMS from 01-10-2024; draft GSTR-2B on the 14th; a credit note may wait no period, and one period from 01-10-2025; the
    reduction of ITC on accepting a credit note, and bills of entry, from 01-10-2025.
64. A credit note rejected by a customer comes back into 3.1 of GSTR-3B in the period of the rejection, at the earliest the one after the note's own. Period and
    amount can be changed. Amended credit notes are not added back by themselves.
65. A bill of entry can wait without a limit of time here, because no limit was found for it.
66. Giving back less ITC than the credit note has needs a remark.
67. An answer given after GSTR-2B was made stops GSTR-3B here until GSTR-2B is taken in again.
68. The layout of the IMS files, in and out, was not tried on the portal. E-commerce documents and bills of entry are not in the file; they are answered on the
    portal. What customers did to the client's documents is typed in by hand.
69. Due dates of the forms filled in on the portal (Part G), each with its first day: ITC-04 on the 25th of the month after the half-year or year, half-yearly
    above Rs 5 crore of turnover in the year before (from 01-10-2021); ITC-01 within 30 days; GSTR-10 within three months; the replies to DRC-01B (from
    26-12-2022) and DRC-01C (from 04-08-2023) within seven days. All can be changed on the task.
70. TDS & TCS credit has no due date of its own. The due date of GSTR-3B is shown, because the credit has to be accepted before the tax is paid.
71. ITC-04 for periods before 01-10-2021, when it was quarterly, is not followed.
72. The tax liability breakup goes by the date of the invoice or note. An amendment counts with its difference in the month of what it amends. Tax on
    reverse-charge purchases is not split, and interest on the tax of an earlier month is not worked out.
73. "Annual return filing is not yet started" is shown until the last day of the year. The portal may open GSTR-9 later than that.

## TDS and TCS (Stages 0T to 12T)

`apps/tds/`, screens under **TDS**. The brief is `reference/tds-pack/PROMPT.txt`; what is built, tested, assumed and still open stands, stage by stage, in
`reference/tds-pack/PROGRESS.md`. Read that first.

- **Two Acts.** The earlier of payment and credit decides: up to 31-03-2026 the 1961 Act (24Q, 26Q, 27Q, 27EQ), from 01-04-2026 the 2025 Act (138, 140, 144, 143).
  Form numbers, codes, rates, limits, due dates, labels and the official file formats are rows (`seed_data.py`, `official/`), changed under TDS > Rates and dates.
- **The workspace (12T, `work/`, `pages/TdsWork.tsx`, `components/TdsWork*.tsx`).** A click on TDS opens one file: one TAN in one year with all four forms and all four quarters inside
  (`TdsYearFile`), at `/tds/{file}/{form}/{quarter}/{screen}`. Records stand in columns and fields in rows; a cell is saved when it is left. No TAN is needed to begin: a New File hangs on a
  client with `unsaved=True`, which no list, reminder or report shows, until the first Save gives it a name. Rows, lists and menus are data (`official/work.json`, tables `TdsScreenRow`,
  `TdsListItem`, `TdsMenuEntry`); the server sends them with every screen. A window that needs a government site opens its page or takes a file, shows the values to copy, and says so.
- **Firm view** (`/tds/firm`): the pages about all clients, as before. Old addresses of a return lead into the workspace.
- **Demo client**: made-up data in the user's own firm (`work/demo.py`, `official/work_demo.json`), opened on the first visit, File > Open demo client later, taken away with one button in Settings.
- **The way of a return.** Deductor, deductees, challans, deductions (typed, pasted, from Excel, from an old return file), the checks, the draft, the return file,
  the official checking utility, review by somebody else, the portal (a person does that), the receipt. Then the return is locked, in the database too.
  Afterwards: status, defaults, corrections from the consolidated file, certificates.
- **Without a TAN**: Form 141 and the old 26QB to 26QE (Forms by PAN). **For the firm**: Work (one line for each TAN), reminders, tasks, reports, the TDS part of the tax audit report.
- **Nothing leaves by itself.** CA Mitra logs in nowhere, files nothing and pays nothing.

| To set in `backend/.env` | For |
|---|---|
| `CAMITRA_FVU_DIR`, `CAMITRA_JAVA` | the official checking utility: a folder with `v1.2` and `v9.5` as Protean hands them out, and Java. Without them the user checks the file on their own computer and brings the result back |
| `CAMITRA_ALERT_FROM`, `CAMITRA_MAIL_*` | certificates and reminders by e-mail |
| `CAMITRA_PAN_CHECK_*` | a licensed PAN verification service |

```powershell
..\venv\Scripts\python.exe manage.py seed_tds        # the tables; "seed" does it too, run it again after an update
..\venv\Scripts\python.exe manage.py poll_filings    # once a day: reminders of TDS, with the alerts of the other returns
..\venv\Scripts\python.exe manage.py seed_tds_workspace --firm 1   # the demo client of the workspace in this firm; "seed --demo" does it too
..\venv\Scripts\python.exe manage.py seed_tds_demo   # a demo firm with made-up data; only where DJANGO_DEBUG=1. Logins tds-preparer and tds-reviewer
```

**The whole way in a browser**: `backend/tests/browser/tds_journey.cjs` goes from a new file to the tax audit report, in Chrome. It writes, so give it a
server with a throwaway database. How to start it stands at its top.

## Accounting

`apps/accounting/`, screens in `frontend/src/accounting/`, under **Accounting**. A client of CA Mitra can have books: double entry, sales, purchases, banking, stock, assets, projects, year end and final accounts. What is built, decided and open stands in `reference/accounting-pack/PROGRESS.md` (kept out of the public repository, like the brief).

- **Rows, not code.** Pages, menus, lists, forms, reports, rights and ready accounts are rows of `AcSpec`, filled by `manage.py seed_accounting` from `official/spec.json` (the owner's) and `official/more.json` (what the product adds: limits, notes, layouts). A new field or menu entry starts there. React draws what the server sends and works out nothing.
- **One way into the books.** `save.py` checks a form, `store.py` writes the document, `posting.py` makes its entry. Every number of a ledger or a report comes from `EntryLine` through `ledger.py`. Posted entries and the audit trail are locked by PostgreSQL triggers: a document is made void with a reason, its number stays used. `health.py` holds the checks that must always be true (both sides equal, sub-ledgers agree with their ledger, stock, GST).
- **Who may what.** `Access` joins the role in CA Mitra (partner, reviewer, preparer) with the role in the books; the server asks it for each call. Entries of an Article wait for approval, and nobody approves their own.
- **Banking** (`banking.py`, `statement.py`, `recon.py`): statement from CSV, XLSX or PDF, best match, rules, reconciliation. No bank password is ever asked. Where a cheque is printed is set for each bank.
- **Imports** (`imports.py`, `importdocs.py`, `importbal.py`, `tally.py`): a preview is a real run that is taken back; an import can be undone. Large ones run as a job.
- **To the rest of CA Mitra** (`connect.py`, `gstsend.py`): documents go into the GST and TDS modules after a question, profit and depreciation into the income tax sheet. A person sends each of them; nothing is filed.
- **Final accounts** (`final.py`, `finalpage.py`) in four formats, with notes, mapping and the lists for the tax audit (`taxaudit.py`): cash above the limit, small enterprises paid late, TDS not deducted or not paid, depreciation by block, loans in cash. They say DRAFT until the year is closed and every ledger is mapped.
- **The firm's own work** (`ownwork.py`): one client is marked as the books of the firm (Settings, Organisation Profile). Its projects are the clients of CA Mitra, the time sheet offers their open GST and TDS tasks, and the report Hours and Fee by Client shows what each of them cost and paid.

```powershell
..\venv\Scripts\python.exe manage.py seed_accounting            # after any change to official/*.json
..\venv\Scripts\python.exe manage.py seed_accounting --demo 1   # two demo clients for firm 1; never for a live firm
..\venv\Scripts\python.exe manage.py accounting_daily           # every night: checks, reminders, recurring and scheduled work
```

`accounting_daily` has to be started by the server's scheduler once a day. Without it recurring documents, reminders, scheduled reports and the nightly checks do not run. It sends nothing: mails are made ready, a person sends them.

## Points for a CA to confirm (marked VERIFY in `apps/taxrules/seed_data.py`)

1. Rule 2BB allowances under the new regime: the guide allowed helper / academic / uniform allowances in both regimes;
   the 115BAC proviso to Rule 2BB covers only travel / daily / conveyance, so they are set to old regime only.
2. ITR-1 house property count for AY 2026-27 (set to 2; check it against the notified form).
3. Due date u/s 139(1) (31-07-2026), which drives 234A and 234F: change it if CBDT extends it.
4. Superannuation: the old ₹1.5 lakh exemption is treated as subsumed in the ₹7.5 lakh aggregate limit of s.17(2)(vii).
5. Motor car perquisite amounts, Rule 3(2) (`perq_car_*`).
6. Family pension deduction of up to ₹25,000 under the new regime (₹15,000 in the old).
7. Pass through income (REIT / InvIT / AIF) is treated as not reportable in ITR-1.
8. Minimum tax rates, not in the brief: AMT 18.5% and MAT 15%.
9. Due dates for the other statuses (Finance Act 2026), accounts not under audit: 31-08-2026 for a firm and for everyone else with
   business income, otherwise 31-07-2026. Companies, trusts, co-operative societies and local authorities: 31-10-2026, because their
   accounts are audited. CBDT Circular 7/2026 is reported to have moved 31-10-2026 to 21-11-2026; that is not entered (`itr_due_date`).
10. Rebate u/s 87A is for resident individuals only, so an HUF has none.
11. 80GGA is refused to every status with business income, because s.80GGA(3) says so; the brief named firms only.
12. A foreign company is outside MAT only if the conditions of s.115JB Explanation 4 / 4A are met; the sheet says so.
13. Domestic company: only s.115BAA is set up. The normal rates and s.115BAB can be added as rows.
14. An updated return u/s 139(8A) does not compute the additional tax u/s 140B yet.
15. A house property loss under the new regime is not carried forward (s.115BAC(3) deems it given effect to). Some published
    guidance says a let-out loss can be carried forward: change `hp_loss_carry_forward` if the CA takes that view.
16. Interest on provident fund contributions is shown under Salaries, as asked; the ITR forms report it under Other Sources.
17. Interest u/s 234A is not reduced for self-assessment tax paid before the due date (CBDT Circular 2/2015).
18. The new fee u/s 234-I on a late revised return (Rs 1,000 up to Rs 5 lakh of income, otherwise Rs 5,000) is charged when it is
    filed after 31-12-2026, as in the department's ITR-1 validation rules no. 324 and 328.
19. HRA is offered in both regimes and is exempt only in the old one; leave travel, children and hostel are offered in the old one only.
20. Exempt perquisites u/s 10(7) and 10(10CC), and "other", are allowed in both regimes.
21. Expenses against bank interest take the return off ITR-1 (ITR014).
22. The AIS reader was built without a real AIS. Try it on one real file before relying on it. The table layout of the PDF is assumed.
23. Time limits: 30 days to verify a return, 15 days to answer a defect notice, 4 years to rectify, 48 months for an updated return.
24. The split of a self-assessment challan between tax, surcharge and cess (in proportion), and the fee u/s 234F under "Others".
25. A correction return keeps the interest u/s 234A and the fee u/s 234F of the original filing date.
26. Dividends from a foreign company take the return off ITR-1.
27. HRA in the e-return is compared for the whole year, as the department does; the metro percentage is used if any month was in a metro.
28. Interest u/s 234A / 234B / 234C can be switched off by a setting. The law still charges it; the sheet shows what it would be.
29. Losses are carried 8 years (speculation 4), depreciation without limit, minimum tax credit 15 years; a late return (139(4)) loses the
    year's business, speculation and capital losses (s.80), not the house property loss or the depreciation.
30. What a loss is set off against, and in which order, is still entered by the preparer in "Brought forward losses set off"; the
    software only refuses more than the balance.
31. A Form 10-IC option is treated as final. A Form 10-IEA option can be withdrawn; with business income it cannot be taken again (REG002).
32. The section printed beside each item of the lists (`section_seed.py`), 155 sections in all.
33. Heads closed to a status follow the practice's Excel list. It leaves self-occupied property open to firms, LLPs, associations, trusts
    and societies, although s.23(2) speaks of the owner's own residence. In the list "Other sources" of a local authority was ticked but
    could not be used: it is closed here, as marked.
34. Maximum marginal rate (AOP-MMR, BOI-MMR, PDT-MMR): 30% with the highest surcharge whatever the income, 25% in the new regime and 37% in
    the old. The Special Bench of the ITAT, Mumbai (Araadhya Jain Trust, April 2025) allows the surcharge by the amount of income: to
    follow it, type that figure on the surcharge row or change `surcharge_flat_rate`.
35. AOP and BOI are taxed by the slabs. Not covered: an association with a foreign company as a member (its higher rate), and the lower
    surcharge ceiling of one whose members are all companies. Which of AOP and AOP-MMR applies (s.167B) the preparer decides.
36. PDT stands for private discretionary trust, as in the department's ITR-5 rules. PDT uses the slabs, only in the cases of the provisos
    to s.164(1); otherwise it is PDT-MMR.
37. A trust filing ITR-7 is taxed as an association on what is left after "Income exempt u/s 11, 12 or 10(23C)", a figure the preparer
    enters (s.164(2)). Not covered: the working of s.11, income taxed at the maximum marginal rate for a breach of s.13, and s.115BBI.
38. LLP and local authority: 30%, surcharge 12% above 1 crore. Co-operative society: 10% / 20% / 30% slabs, surcharge 7% above 1 crore and
    12% above 10 crore, AMT 15%; the options u/s 115BAD and 115BAE are not set up and the deduction u/s 80P is typed in.
39. The unused basic exemption is set against gains u/s 112A for a resident individual or HUF only (proviso to s.112A(2)).
40. An individual's business or profession is entered as net figures. A loss is not set off against salary (s.71(2A)); a house property loss
    is taken against salary first. The profit and loss account and balance sheet of ITR-3 are not asked for.
41. The fee u/s 234F with nil income: charged to a firm, an LLP or a company, which must file whatever the income; to the others only where
    the income (for a trust: before the exemption) is above the basic exemption.
42. Rates of the years A.Y. 2020-21 to 2025-26, used for relief u/s 89 only (`print_taxrules` lists them). No page read confirms these: the
    surcharge of 25% and 37% in A.Y. 2020-21; the rebate u/s 87A of up to 12,500 in the new regime for A.Y. 2021-22 to 2023-24; its maximum of
    25,000 and the marginal relief above 7 lakh for A.Y. 2024-25 and 2025-26; marginal relief on the surcharge. They have not been compared
    with `taxForYear` of the reference pack yet, because the pack is not in the repository.
43. Relief on gratuity, rule 21A(3): the taxable gratuity at this year's average rate, less the same at the average of the average rates of the
    three years before (two for a service below 15 years; none below 5), a third (or half) of it added to the income of each. Commuted pension,
    rule 21A(5): the same with three years.
44. Relief on compensation on termination, rule 21A(4): not worked out. The claim gives 0 and an error until the CA states the rule.
45. Relief u/s 89 and the exemption u/s 10(10C) for one retirement (proviso to s.89): the software refuses the relief on compensation as soon
    as any VRS amount is exempt on the return.
46. Form 10E not filed is an error, but the relief stays in the figures while the return is a draft; the return cannot be approved with it.
47. 80CCD(2) in the old regime: 14% for Central and State Government, 10% for everyone else, PSUs included.
48. 80JJAA: the other conditions (tax audit, days of employment, pay of up to 25,000 a month) are not asked for.
49. Late return of an individual or HUF without business income: only the new regime (s.115BAC(6)). With business income Form 10-IEA decides.
50. The CA's specimen workbook of Meera Rao claims 80CCD(2) without the contribution in salary, and relief u/s 89 of 5,000 as a typed figure.
    Under points 42 to 47 ten of its rows come out differently (`since_then` in `tests/test_pickers.py`; the workbook's own figures stand beside it).
51. Form 16 window, gratuity of a government employee: limited to ₹25,00,000 (`gratuity_exempt_limit_govt`), as in the user's `form16.js`;
   s.10(10)(i) exempts it in full.
52. Form 16 window, children education and hostel: up to ₹9,600 (two children, twelve months), whatever the number of children or months.
53. Form 16 window, entertainment allowance: one-fifth is taken of basic and DA together; s.16(ii) says salary.
54. Form 16 window: commuted pension, LTA and conveyance have no limit there; the CA types the exempt figure.
55. House property window: unpaid rent is taken off after the higher of actual and expected rent is chosen. Under s.23(1) with Rule 4 it
   comes off the actual rent first, which gives more income where the expected rent is higher.
56. House property window: two self-occupied houses that both fall under the ₹30,000 limit share it. The sample would allow it for each.
57. House property window: the ₹30,000 limit applies when it is ticked. The dates of the loan only bring up a note.
58. Chapter VI-A list: 80GG is worked out before 80G, on the income left after the other deductions.
59. Chapter VI-A list: 80EE and 80EEA take only what the CA enters as interest above the ₹2,00,000 of s.24(b); the split is not checked.
60. Chapter VI-A list: 80-IA to 80-IE, 80JJA, 80LA and 80P take the figure of the audit report; the profit limits are not worked out.
61. Chapter VI-A list: a health premium paid for several years at once (80D) is not spread over the years.
62. Chapter VI-A list: life insurance premium above 10% (or 20%) of the sum assured is not checked.
63. Chapter VI-A list: 80CCH(1) and (2) are limited together to 46.2% of salary u/s 17(1), as in the sample.
64. Chapter VI-A list: 80PA and 80-ID are not in it. 80LA(1A) is offered under s.115BAA and the new regime; s.115BAB is not covered.
65. Chapter VI-A list: other statuses than the six of the sample use the list of an AOP; a foreign company also sees 80LA(1), and a local
   authority does not see 80GGC.
66. ITR-1 file: the type of disability is given as "1" where Form 10-IA is entered, and the format has no box for the reference number (ARN)
   of a donation.
67. Salary: an exemption typed by hand is limited to the amount received and is dropped when the regime changes; it must be typed again.
68. Salary: a row the firm adds to the list is fully taxable and is reported under the group chosen for it.
69. Form 12BA: only the car and the perquisites with a row of their own go to that row; the others arrive as "Other perquisite" with their name.
    The reader was tried on made-up certificates only; a real Form 12BA is still needed.
70. Border, remote or disturbed area allowance: no exemption beside a field area allowance; beside the counter-insurgency allowance there is
    only a warning, because the sources differ on whether the whole border allowance or only the disturbed area part is barred.
71. Border, hilly and tribal area allowances: the places are shown by examples. The limits were checked against the rule text of 2010 and a
    summary for A.Y. 2026-27, not against the department's current text, which could not be read.
72. Judges' allowances and medical treatment: fully taxable until the CA gives the conditions of the exemption.
73. Foreign allowance u/s 10(7): exempt only where the type of employer is Central or State Government.
74. PF withdrawn before 5 years: the taxable part is typed by hand until its calculator is built (Part D).
75. Employer's contribution to superannuation is kept in the perquisites list, although it is not in the list of Part C.
76. Loan from the employer: tax-free up to 20,000 in all, Rule 3(7)(i) of the 1962 Rules (corrected from 2,00,000 on 26-12-2026 at the firm's
    instruction; 2,00,000 applies from 1-4-2026). When A.Y. 2027-28 is loaded, its limit is 2,00,000.
77. Specified employee: only the salary of this employer is counted against 4,00,000; with a second employer the CA answers in the employer's details.
78. Employer's transport is charged to a specified employee only, and never for journeys to the office.
79. Medical treatment: the cases that are not a perquisite follow the proviso to s.17(2); the text of the proviso was not read at the source.
80. Leave travel: where the fare limit is not entered, only the amounts received and spent are compared.
81. New computation sheet: the rules in the supplied files and the answers of the 25 demo clients are taken as they came; no CA has signed them.
82. New sheet: the last dates and the kind of paper or form of each row (`docs.js`), and the order in which losses are set off against gains.
83. New sheet: details of the interest u/s 234B and 234C, the 5% limit of head office costs (s.44C), and the treaty rate typed by the preparer.
84. New sheet: income u/s 89A stands under other sources; the earlier sheet has it under salary, so the standard deduction can differ.
85. New sheet: relief u/s 89 is an amount typed by hand; the year-wise working is on the earlier sheet only.

Open gate, still not passed: 30 returns the firm has already filed, re-entered and matching to the rupee. Only AY 2026-27 rates are
loaded; the returns of an earlier year need that year's rates first. A.Y. 2027-28 falls under the Income-tax Act, 2025: its rates,
sections, sheet and forms have to be entered before anything can be carried forward into it.

Out of scope so far: STCG screens and LTCG u/s 112 (its 12.5% rate is in the table, no row uses it yet), for every status: capital gains
is LTCG u/s 112A; accounts behind the net business figures; e-return files other than ITR-1.
