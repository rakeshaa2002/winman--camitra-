// The whole way of a TDS return in a real browser, from a new file in the workspace to the tax audit report. Every name and number is made up.
//
// It writes into the database behind API, so only ever give it a throwaway one. It needs: Chrome, playwright-core, a built frontend, a server
// that is told where the official checking utility is (CAMITRA_FVU_DIR, CAMITRA_JAVA), and two users of one firm, a preparer and a reviewer.
//   API=http://127.0.0.1:8231 DIST=../frontend/dist PYTHON=python OUT=/tmp/journey node tests/browser/tds_journey.cjs     (from backend)
// The deductor is a government office that pays by book entry: that is the only kind the utility checks without the file of a bank.
const http = require("http"), fs = require("fs"), path = require("path"), { execFileSync } = require("child_process");
const { chromium } = require(process.env.PLAYWRIGHT || "playwright-core");
const E = process.env, API = E.API, DIST = E.DIST || path.join(__dirname, "../../../frontend/dist"), OUT = E.OUT || path.join(require("os").tmpdir(), "tds-journey"), CHROME = E.CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const USERS = { preparer: E.PREPARER || "preparer", reviewer: E.REVIEWER || "reviewer" }, PASSWORD = E.DEMO_PASSWORD || "camitra-demo";
if (!API) { console.log("Say with API= which server to use. Its database must be a throwaway one."); process.exit(2); }
fs.mkdirSync(OUT, { recursive: true });

const L = "ABCDEFGHIJKLMNOPQRSTUVWXYZ", pick = () => L[Math.floor(Math.random() * 26)], num = (n) => String(Math.floor(Math.random() * 9 * 10 ** (n - 1)) + 10 ** (n - 1));
const pan = (kind) => pick() + pick() + pick() + kind + pick() + num(4) + pick();
const TAN = (() => { const n = num(5); return "BLR" + pick() + n + "ABCDEFG"[Number(n) % 7]; })(), TOKEN = num(15), NAME = "Office of the Demo Controller " + num(4), OFFICE = pan("G");
const PEOPLE = [{ name: "Ravi Builders", pan: pan("P"), amount: 585970, tax: 5860 }, { name: "Sita Painters", pan: pan("P"), amount: 100000, tax: 1000 }, { name: "Kiran Transport", pan: pan("P"), amount: 200000, tax: 2000 }];
const WRONG = pan("P"), NEW_PAN = pan("P"), TOTAL = PEOPLE.reduce((n, p) => n + p.tax, 0);
/** The Deductor screen, in the order in which it is typed. */
const BOXES = { tan: TAN, pan: OFFICE, name: "OFFICE OF THE DEMO CONTROLLER", door: "12", road: "MARKET ROAD", area: "OLD TOWN", city: "Bengaluru", district: "BENGALURU", state: "Karnataka", pincode: "560001", mobile: "9800000001", email: "office@example.com", deductor_type: "Central Government",
  p_name: "ASHA DEMO", p_designation: "Officer", p_mobile: "9800000002", p_email: "asha@example.com", p_pan: "ABCPA5678L", ministry: "Agriculture", pao: "PAO1", ddo: "DDO1", ain: "1000005" };

const bad = [], check = (what, ok, more = "") => { console.log(`${ok ? "ok   " : "FAIL "}${what}${ok ? "" : `  ${String(more).slice(0, 400)}`}`); if (!ok) bad.push(what); };
const made = (what, name, given) => { const to = path.join(OUT, name); execFileSync(E.PYTHON || "python", ["-m", "tests.browser.journey_files", what, to, JSON.stringify(given)], { cwd: path.join(__dirname, "../.."), stdio: ["ignore", "inherit", "inherit"] }); return to; };
/** The built pages, and /api passed on to the server. */
const serve = (problems) => new Promise((done) => { const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css" }; const srv = http.createServer((q, r) => {
  const u = new URL(q.url, "http://x");
  if (u.pathname.startsWith("/api")) return q.pipe(http.request(API + q.url, { method: q.method, headers: q.headers }, (a) => { if (a.statusCode >= 500) problems.push(`API ${a.statusCode} ${u.pathname}`); r.writeHead(a.statusCode, a.headers); a.pipe(r); }));
  const f = path.join(DIST, u.pathname), there = fs.existsSync(f) && fs.statSync(f).isFile() ? f : path.join(DIST, "index.html"); r.writeHead(200, { "Content-Type": TYPES[path.extname(there)] || "application/octet-stream" }); r.end(fs.readFileSync(there));
}); srv.listen(0, "127.0.0.1", () => done(srv)); });

(async () => {
  const problems = [], srv = await serve(problems), base = `http://127.0.0.1:${srv.address().port}`, browser = await chromium.launch({ executablePath: CHROME, args: ["--disable-gpu", "--disable-extensions"] }), began = Date.now();
  const ctx = await browser.newContext({ baseURL: base, viewport: { width: 1366, height: 768 }, acceptDownloads: true }), page = await ctx.newPage(); page.setDefaultTimeout(15000);
  await ctx.route("**/*", (r) => (new URL(r.request().url()).host === new URL(base).host ? r.continue() : r.abort())); // nothing leaves this computer
  page.on("pageerror", (e) => problems.push(`PAGE ${e.message}`)); page.on("dialog", (d) => d.accept());
  let step = 0; const shot = (n) => page.screenshot({ path: path.join(OUT, `${String(++step).padStart(2, "0")}_${n}.png`) });
  const click = (name, more = {}) => page.getByRole("button", { name, ...more }).click(), text = (s) => page.textContent(s), has = (s, re) => page.waitForFunction(([q, t]) => new RegExp(t).test(document.querySelector(q)?.textContent ?? ""), [s, re.source]);
  const get = async (name, to) => { const [d] = await Promise.all([page.waitForEvent("download"), click(name)]); const at = path.join(OUT, to); await d.saveAs(at); return at; };
  const enter = async (who) => { await page.goto("/login"); await page.evaluate(() => localStorage.clear()); await page.goto("/login"); await page.locator("input[type=text], input:not([type])").first().fill(USERS[who]); await page.locator("input[type=password]").fill(PASSWORD); await click("Sign in"); await page.waitForURL(/computations/); };
  /** The workspace has the answer to the last change. */
  const ready = () => page.waitForSelector('.tw-page[data-here="1"][data-busy=""]'), win = (name) => page.locator(`.tw-win[data-win=${name}]`);
  /** Types into one box of a screen: a field of the deductor, or a cell of a column (0 is the first). */
  const type = async (key, value, col = null) => { await page.locator(`td[data-key="${key}"]`.replace(/^.*$/, (x) => (col === null ? x : `tr[data-key="${key}"] td[data-c="${col}"]`))).first().click(); const box = page.locator("input[data-cell]").first(); await box.fill(value); await box.press("Enter"); await page.waitForTimeout(120); await ready(); };
  const show = async (ret, tab, more = "") => { await page.goto(`/tds/returns/${ret}?tab=${tab}${more}`); await page.waitForURL(/\/tds\/\d+\/\d+\/\d\//); await ready(); };
  try {
    // 1. a New File, the deductor, and the first Save makes the client
    await enter("preparer"); await page.goto("/tds/new/140/1/deductor"); await ready(); for (const [k, v] of Object.entries(BOXES)) await type(k, v);
    await page.locator(".tw-head .tw-copy").click(); await page.getByRole("button", { name: "Yes", exact: true }).click(); await page.waitForFunction(() => /MARKET ROAD/.test(document.querySelector('td[data-key="p_road"]')?.textContent ?? "")); await ready(); check("1. the address is copied to the responsible person", /MARKET ROAD/.test(await text('td[data-key="p_road"]'))); await shot("deductor");
    await page.keyboard.press("Control+s"); await win("save").locator("#tw-name").fill(NAME); await win("save").locator("#tw-status").selectOption({ label: "Government" }); await win("save").getByRole("button", { name: "Save", exact: true }).click(); await page.waitForURL(/\/tds\/\d+\/140\/1\//); await ready();
    const file = page.url().match(/tds\/(\d+)/)[1], api = (to) => page.evaluate((u) => fetch(`/api/tds/${u}`, { headers: { Authorization: `Token ${localStorage.getItem("camitra.token")}` } }).then((r) => r.json()), to);
    const { ret } = await api(`work/${file}/140/1/deductor`), client = (await api("tans")).tans.reduce((a, b) => (a.id > b.id ? a : b)).client; check("   the file is saved, the deductor is complete", ret > 0 && !(await api(`work/${file}/140/1/errors`)).errors.length, JSON.stringify((await api(`work/${file}/140/1/errors`)).errors)); await shot("saved");

    // 2. Excel in
    await page.keyboard.press("Control+e"); await win("excel").waitFor(); await page.getByLabel("Export format for importing").check(); const blank = await get("Continue", "blank.xlsx");
    const filled = made("excel", "filled.xlsx", { blank, rows: { Challan: [{ "Challan ID": 1, Date: "30-04-2026", "Payment code": "1023", Tax: TOTAL, "Book entry": "Yes", "Serial no.": "00001", "BSR code": "1000206" }],
      Deduction: PEOPLE.map((p, i) => ({ "Challan ID": 1, Name: p.name, PAN: i === 1 ? "ABC" : i === 2 ? WRONG : p.pan, Amount: p.amount, "Date paid": "10-04-2026" })) } });
    await page.getByLabel("Import from Excel").check(); await page.setInputFiles("#tw-xl", filled); await click("Continue"); await page.waitForSelector(".import-table tbody tr[data-key]"); check("2. Excel is read, the wrong row comes first", (await page.locator(".import-table tr[data-key]").count()) === 1); await shot("import_wrong");
    await page.locator("td[data-cell=pan]").first().click(); await page.keyboard.type(PEOPLE[1].pan); await page.keyboard.press("Enter"); await has(".import-table", /No row is wrong/); await page.locator(".chip-btn", { hasText: "All" }).click(); await page.waitForFunction(() => document.querySelectorAll(".import-table tr[data-key]").length === 3); await shot("import_right");
    await click(/^Save in Form 140/); await page.waitForSelector("[data-done] .alert.ok"); await page.goto(`/tds/${file}/140/1/deduction`); await ready(); await has(".tw-grid", /Kiran Transport/); check("   put right on the page and saved", /Utilised[^0-9]*8,860/.test(await text(".tw-page")), await text(".tw-page")); await shot("deductions");

    // 3. PANs and challans against what the portal says
    const pans = made("table", "pans.xlsx", { pages: { Result: [["Sr", "PAN of deductee", "Name as per records", "PAN Status"], ...PEOPLE.map((p, i) => [i + 1, i === 2 ? WRONG : p.pan, i === 2 ? "" : p.name.toUpperCase(), i === 2 ? "Invalid PAN" : "Valid and Operative"])] } });
    await page.goto(`/tds/${file}/140/1/deductee`); await ready(); await page.locator('tr[data-key="pan"] td[data-c="0"]').click({ button: "right" }); await page.getByRole("menuitem", { name: /All PANs/ }).first().click(); await win("pan").waitFor(); await page.setInputFiles("#tw-panfile", pans); await click("Save these results"); await has(".tw-win[data-win=pan]", /3 PANs are checked.*1 PAN is invalid/); check("3. one PAN is invalid", true); await shot("pans"); await win("pan").getByRole("button", { name: "Close", exact: true }).last().click();
    await page.keyboard.press("F10"); await page.waitForURL(/challan/); await ready(); await page.locator('tr[data-key="date"] td[data-c="0"]').click({ button: "right" }); await page.getByRole("menuitem", { name: /All/ }).first().click(); await page.getByRole("menuitem", { name: "IT website" }).last().click(); await win("verify").waitFor(); await page.setInputFiles("#tw-bankfile", { name: "list.csv", mimeType: "text/csv", buffer: Buffer.from(`BSR Code,Date of Deposit,Challan Serial No,Section,Tax,Total\n1000206,30/04/2026,00001,1023,${TOTAL},${TOTAL}\n`) });
    await click("Proceed"); await has(".tw-win[data-win=verify]", /Matched 1/); await win("verify").getByRole("button", { name: "Close", exact: true }).last().click(); await has('tr[data-key="verify"]', /Matched/); check("   the challan is as the list has it", true); await shot("challans");

    // 4. what stands in the way
    await show(ret, "check", "&part=deductions"); await page.waitForSelector("[data-line='Kiran Transport']"); check("4. without a valid PAN more tax was due", /38,000/.test(await text("[data-line='Kiran Transport']")), await text("[data-line='Kiran Transport']")); await shot("short");
    await page.goto(`/tds/${file}/140/1/deductee`); await ready(); const col = (await page.locator('tr[data-key="name"] td[data-c]').allTextContents()).findIndex((x) => x.includes("Kiran Transport")); await type("pan", PEOPLE[2].pan, col);
    await page.locator(`tr[data-key="pan"] td[data-c="${col}"]`).click({ button: "right" }); await page.getByRole("menuitem", { name: /^Get PAN Name & Status/ }).first().click(); await win("pan").getByLabel("PAN holder's name").fill("Kiran Transport"); await win("pan").getByRole("button", { name: "Save", exact: true }).click(); await has(".tw-win[data-win=pan]", /Saved\./);
    await show(ret, "check", "&part=deductions"); await page.waitForSelector(".tds-check"); await page.waitForTimeout(700); check("   the PAN is put right: nothing is short", !(await page.locator("[data-line='Kiran Transport'].differs").count())); await shot("right");

    // 5. the draft and the client's yes; 6. the file, checked by the official utility
    await page.goto(`/tds/${file}/140/1/deduction?win=paper`); await page.waitForSelector(".paper-table"); check("5. the draft says that it is one", /DRAFT/.test(await text(".paper-head"))); await shot("draft"); await page.keyboard.press("Escape");
    await click(/It was sent to the client/); await page.locator("select[name=way]").selectOption({ label: "Email" }); await page.getByLabel("To whom").fill("Asha Demo, asha@example.com"); await page.locator("[data-part=draft] form").getByRole("button", { name: "Save" }).click(); await page.waitForSelector("[data-approval=WAITING]");
    await click("Enter the answer"); await page.locator("select[name=answer]").selectOption("APPROVED"); await page.getByLabel("Who answered").fill("Asha Demo"); await page.locator("[data-part=draft] form").getByRole("button", { name: "Save" }).click(); await page.waitForSelector("[data-approval=APPROVED]"); check("   the client's yes is noted", true);
    await show(ret, "file"); await win("ereturn").waitFor(); await page.locator("input[name=earlier]").first().check(); const make = () => win("ereturn").locator("footer .tw-main").click(); await make();
    await page.waitForFunction(() => document.querySelector("[data-win=ask-errors], [data-win=ask-warnings]") || /found no error|error/.test(document.querySelector("[data-win=ereturn]")?.textContent ?? ""), null, { timeout: 90000 }); await shot("asked");
    if (await win("ask-warnings").count()) { await click("Show the warnings"); await page.waitForSelector(".tds-findings tbody tr"); for (const b of await page.locator(".tds-findings tbody input[type=checkbox]").all()) await b.check(); await page.getByLabel(/may stay/).fill("Looked at, it is right"); await click("Accept", { exact: true }); await page.waitForFunction(() => !document.querySelector(".tds-findings tbody input[type=checkbox]")); await win("findings").getByRole("button", { name: "e-Return" }).click(); await win("ereturn").waitFor(); await make(); }
    await page.waitForFunction(() => /found no error|What the utility says/.test(document.querySelector("[data-win=ereturn]")?.textContent ?? ""), null, { timeout: 90000 }); check("6. the official utility finds no error in the file", /found no error/.test(await text("[data-win=ereturn]")), await text("[data-win=ereturn]")); await shot("file");

    // 7. filed: approved by somebody else, uploaded and verified on the portal by a person, the receipt kept
    await show(ret, "filing"); await page.waitForSelector("[data-part=steps]"); await click("Send for review"); await page.waitForSelector("[data-form=review]"); check("7. who prepared it cannot approve it", !(await page.getByRole("button", { name: "Approve", exact: true }).count()));
    await enter("reviewer"); await show(ret, "filing"); await page.waitForSelector("[data-form=review]"); await click("Approve", { exact: true }); await page.getByRole("button", { name: /Download the ZIP/ }).waitFor(); await click("I have uploaded it"); await page.locator("select[name=how]").selectOption({ index: 1 }); await click(/verified and submitted/); await page.waitForSelector("[data-form=receipt]");
    await page.setInputFiles("[data-form=receipt] input[type=file]", made("receipt", "receipt.pdf", { token: TOKEN, tan: TAN, day: "20-07-2026" })); await page.waitForFunction((t) => document.querySelector("input[name=token_no]")?.value === t, TOKEN); await click("Save and lock the return"); await page.waitForSelector("[data-part=filed]"); check("   the receipt is read, the return is locked", (await text("[data-token]")) === TOKEN); await shot("filed");
    await show(ret, "deductions"); await page.locator('tr[data-key="amount"] td[data-c="0"]').click(); check("   nothing can be typed any more", !(await page.locator("input[data-cell]").count()));

    // 8. the department finds something
    const report = made("table", "report.xlsx", { pages: { Summary: [["Justification Report for Form 140"], ["S.No.", "Type of default", "Amount of default", "Amount reported as interest / others", "Payable"], [1, "Short payment", TOTAL, 0, TOTAL], [2, "Late filing fee", 400, 0, 400], ["", "Net payable (rounded off)", "", "", TOTAL + 400]],
      "Short payment": [["Details of short payment"], ["Sr. No.", "BSR Code", "Date of deposit", "Challan serial no", "Challan amount", "Short payment", "Reason"], [1, "1000999", "30-04-2026", "00001", TOTAL, TOTAL, "Challan mismatch"]] } });
    await show(ret, "defaults"); await page.setInputFiles("[data-part=bring] input[type=file]", report); await page.waitForSelector("[data-part=look]"); await click("Save these defaults"); await page.waitForSelector("[data-default]"); check("8. the defaults are kept, 9,260 in all", (await page.getAttribute("[data-net]", "data-net")).startsWith(String(TOTAL + 400)), await page.getAttribute("[data-net]", "data-net")); check("   the short payment names both BSR codes", /1000999/.test(await text("[data-kind=SHORT_PAYMENT]")) && /1000206/.test(await text("[data-kind=SHORT_PAYMENT]"))); await shot("defaults");

    // 9. the correction, from the consolidated file
    await page.locator("[data-kind=SHORT_PAYMENT]").getByRole("button", { name: "Correct the challan" }).click(); await page.setInputFiles("[data-form=correct] input[type=file]", made("consolidated", "consolidated.tds", { ret })); await page.waitForFunction(() => /Correction|revised|C1/i.test(document.querySelector(".tw-page")?.textContent ?? "")); await page.waitForTimeout(1500); await ready(); const fix = (await api(`work/${file}/140/1/deductee`)).ret; check("9. the correction is a return of its own", fix !== ret, fix);
    await page.goto(`/tds/${file}/140/1/deductee`); await ready(); await type("pan", NEW_PAN, (await page.locator('tr[data-key="name"] td[data-c]').allTextContents()).findIndex((x) => x.includes("Sita Painters")));
    await show(fix, "changes"); await page.waitForSelector("[data-item]"); check("   only a PAN is changed: type C5 and nothing else", (await page.getAttribute("[data-types]", "data-types")) === "C5", await page.getAttribute("[data-types]", "data-types")); await shot("correction"); await click(/What changed, for the client/); await page.waitForSelector(".paper-table"); await page.keyboard.press("Escape");

    // 10. the certificates
    await show(ret, "certificates"); await page.waitForSelector("[data-certificates]"); const bring = async (name, of) => { await page.setInputFiles("[data-part=bring] input[type=file]", made("certificates", name, { tan: TAN, of: of.map(([who, tax]) => [who, `${tax.toLocaleString("en-IN")}.00`]) })); await page.waitForSelector("[data-saved=false]"); };
    await bring("certificates.zip", PEOPLE.map((p) => [p.pan, p.tax]));
    const seen = await text("[data-part=bring]"); check("10. two certificates are found by their PAN", (await page.locator("[data-action=new]").count()) === 2, seen); check("    the one with the PAN that is being corrected is not taken, and it is said why", /Sita Painters was filed with this PAN and has another one now/.test(seen), seen); await click(/^File 2 certificates/); await page.waitForFunction(() => document.querySelectorAll("[data-payee][data-state=DOWNLOADED]").length === 2);
    await bring("certificate_again.zip", [[NEW_PAN, PEOPLE[1].tax]]); await click(/^File 1 certificate/); await page.waitForFunction(() => document.querySelectorAll("[data-payee][data-state=DOWNLOADED]").length === 3); check("    the new one is: all three are here", true); await shot("certificates");

    // 11. the TDS part of the tax audit report
    await page.goto(`/tds/audit/${client}/2026-27`); await page.waitForSelector(".audit-table tbody tr"); await click("Fill empty boxes from the returns"); await page.waitForFunction(() => document.querySelector("[aria-label^='Total payments']")?.value === "8,85,970"); check("11. the audit report has what was filed", /8,85,970/.test(await text("tr[data-nature='1023']")) && /8,860/.test(await text("tr[data-nature='1023']")), await text("tr[data-nature='1023']"));
    await click("Confirm"); await page.waitForSelector(".alert.ok, .alert.err"); check("    confirmed", /Confirmed by/.test(await page.locator(".alert.ok, .alert.err").first().textContent()), await page.locator(".alert.ok, .alert.err").first().textContent()); await get("Excel", "audit.xlsx"); await shot("audit");
  } catch (e) { await shot("stopped").catch(() => {}); check("stopped", false, e.stack); }
  check("no error in the browser or on the server", !problems.length, problems.join(" | ")); console.log(bad.length ? `${bad.length} failed` : `The whole journey passed in ${Math.round((Date.now() - began) / 1000)} s. Pictures: ${OUT}`); await browser.close(); srv.close(); process.exit(bad.length ? 1 : 0);
})();
