// Invoice edits, end to end in Chrome, desktop and phone, against the local
// dev servers (API :8000, Vite :5173). Local only: adds a customer, invoices
// and a staff member to the demo company.
//   1. Debit notes: add a charge to a paid invoice, and to an overdue one.
//   2. A trusted staff member corrects a sent invoice; the admin is told.
//   3. A voided invoice is copied into a new draft.
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
const require = createRequire(import.meta.url);
const { chromium } = require("C:/Users/Admin/AppData/Roaming/npm/node_modules/@playwright/cli/node_modules/playwright-core");

const base = "http://localhost:5173";
const api = "http://localhost:8000/api/v1";
const stamp = new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-");
const out = `C:/Users/Admin/Downloads/YGT certification/invoice edits ${stamp}`;
mkdirSync(out, { recursive: true });
const results = [];
const check = (name, ok, detail = "") => {
  results.push(ok);
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? `  (${detail})` : ""}`);
};
const run = Date.now().toString(36).slice(-4);
const day = (n) => new Date(Date.now() + n * 864e5).toLocaleDateString("en-CA");

const signIn = async (email, password) => (await fetch(api + "/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password }) })).json();
const admin = await signIn("demo.admin@example.com", "DemoPass-2026");
const caller = (token) => async (method, path, body) => {
  const res = await fetch(api + path, { method, headers: { Authorization: `Bearer ${token.access_token}`, "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
  if (res.status >= 400) throw new Error(`${method} ${path} -> ${res.status} ${await res.text()}`);
  return res.status === 204 ? null : res.json();
};
const call = caller(admin);

// ---------- Seed ----------
const customer = await call("POST", "/customers", { name: `Ops Office Client ${run}`, email: `accounts.${run}@example.com` });
const FOOD = { description: "Office cleaning, November", quantity: "1", unit_price: "4200.00", tax_rate: "15" };
const invoice = async (issue, due) => {
  const inv = await call("POST", "/invoices", { customer_id: customer.id, issue_date: issue, due_date: due, items: [FOOD] });
  await fetch(`${api}/invoices/${inv.id}/send?notify=false`, { method: "POST", headers: { Authorization: `Bearer ${admin.access_token}` } });
  return inv;
};
const unpaid = await invoice(day(-2), day(28));
const paid = await invoice(day(-10), day(20));
await call("POST", `/invoices/${paid.id}/payments?notify=false`, { amount: paid.total, method: "eft" });
const late = await invoice(day(-45), day(-15));
const voided = await invoice(day(-3), day(27));
await call("POST", `/invoices/${voided.id}/void`);
const staffEmail = `lerato.ops.${run}@example.com`;
const staff = await call("POST", "/users", { email: staffEmail, password: "Correct-Horse-9", full_name: `Lerato Ops ${run}`, role: "staff" });
await call("PATCH", "/auth/me", { tour_completed: true }).catch(() => {});
const staffToken = await signIn(staffEmail, "Correct-Horse-9");
await caller(staffToken)("PATCH", "/auth/me", { tour_completed: true }).catch(() => {});

const browser = await chromium.launch({ channel: "chrome", headless: true });
const DESKTOP = { viewport: { width: 1440, height: 900 } };
const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };
const problems = [];
const fourxx = [];
function watch(page, label) {
  page.on("pageerror", (e) => problems.push(`${label} page error: ${e.message}`));
  // A 4xx shows as a console error too: listed (and explained) separately.
  page.on("console", (m) => m.type() === "error" && !/status of 4\d\d/.test(m.text()) && problems.push(`${label} console: ${m.text()}`));
  page.on("response", (r) => {
    if (r.status() >= 500) problems.push(`${label} ${r.status()} ${r.request().method()} ${r.url()}`);
    else if (r.status() >= 400) fourxx.push(`${label} ${r.status()} ${r.request().method()} ${r.url().replace(/^https?:\/\/[^/]+/, "")}`);
  });
}
async function signedIn(options, token) {
  const ctx = await browser.newContext(options);
  await ctx.addInitScript(([a, r]) => {
    localStorage.setItem("access_token", a);
    localStorage.setItem("refresh_token", r);
    localStorage.setItem("ygt-tour-done", "1");
  }, [token.access_token, token.refresh_token]);
  const page = await ctx.newPage();
  return page;
}
const noSideways = (page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
async function visit(page, path, name) {
  const res = await page.goto(base + path, { waitUntil: "networkidle" });
  await page.waitForTimeout(500);
  const wide = !(await noSideways(page));
  check(`${name}: HTTP 200, no sideways scroll`, res.status() === 200 && !wide, wide ? "scrolls sideways" : "");
}
const sheet = (page) => page.getByRole("dialog");

// ---------- 1. Admin adds a charge to a paid invoice ----------
const d = await signedIn(DESKTOP, admin);
watch(d, "desktop admin");
await visit(d, `/invoices/${paid.id}`, "desktop paid invoice");
await d.getByRole("button", { name: "Add a charge" }).click();
await d.waitForTimeout(400);
const s1 = sheet(d);
await s1.getByTestId("debit-description").first().fill("Extra call-out, Saturday");
await s1.getByTestId("debit-qty").first().fill("2");
await s1.getByTestId("debit-price").first().fill("850");
await s1.getByRole("button", { name: /Add another line/ }).click();
await s1.getByTestId("debit-description").nth(1).fill("Municipal permit");
await s1.getByTestId("debit-price").nth(1).fill("300");
await s1.getByTestId("debit-vat").nth(1).fill("0");
await s1.getByTestId("debit-reason").fill("Two extra call-outs and the permit, agreed on site");
check("Sheet adds it up: +R2 255 incl. R255 VAT, and that's what's owed", (await s1.getByText(/2\s?255,00/).count()) >= 2 && (await s1.getByText(/incl\. R\s?255,00 VAT/).count()) === 1);
check("Not overdue: no due date question", (await s1.getByTestId("debit-due").count()) === 0);
await d.screenshot({ path: `${out}/01 desktop add a charge.png` });
await s1.getByRole("button", { name: "Add the charge" }).click();
await d.getByText(/Debit note DN-\d+ added/).waitFor();
await d.waitForTimeout(800);
const card = d.getByTestId("debit-notes");
check("Debit note listed on the invoice with both lines", (await card.getByText("Municipal permit").count()) === 1 && (await card.getByText(/\+ R\s?2\s?255,00/).count()) === 1);
check("Paid invoice is part paid again, R2 255 due", (await d.getByText("Part paid").count()) > 0 && (await d.getByText(/2\s?255,00/).count()) >= 2);
await d.screenshot({ path: `${out}/02 desktop invoice with debit note.png`, fullPage: true });
await card.getByRole("button", { name: "View" }).click();
await d.waitForTimeout(1500);
await d.screenshot({ path: `${out}/03 desktop debit note document.png` });
await d.keyboard.press("Escape");
const notes = await call("GET", `/invoices/${paid.id}/debit-notes`);
const html = await (await fetch(`${api}/debit-notes/${notes[0].id}/document`, { headers: { Authorization: `Bearer ${admin.access_token}` } })).text();
check("The debit note document names the invoice and the reason, with VAT", html.includes("Debit note") && html.includes(paid.invoice_number) && html.includes("agreed on site") && html.includes("charged"));

// ---------- An overdue invoice: the charge gets time to be paid ----------
await visit(d, `/invoices/${late.id}`, "desktop overdue invoice");
await d.getByRole("button", { name: "Add a charge" }).click();
await d.waitForTimeout(400);
const s2 = sheet(d);
check("Overdue: asks when the extra must be paid", (await s2.getByTestId("debit-due").count()) === 1);
await s2.getByTestId("debit-description").first().fill("After-hours callout");
await s2.getByTestId("debit-price").first().fill("650");
await s2.getByTestId("debit-reason").fill("Alarm call-out on Sunday");
await s2.getByTestId("debit-due").fill(day(14));
await d.screenshot({ path: `${out}/04 desktop overdue add a charge.png` });
await s2.getByRole("button", { name: "Add the charge" }).click();
await d.getByText(/Debit note DN-\d+ added/).waitFor();
const lateNow = await call("GET", `/invoices/${late.id}`);
check("Overdue invoice now due on the chosen date and no longer overdue", lateNow.due_date === day(14) && lateNow.status === "sent", `${lateNow.status} ${lateNow.due_date}`);

// ---------- 2. Settings > Team: trust the staff member ----------
await visit(d, "/settings?tab=team", "desktop team settings");
const row = d.locator("li", { hasText: staffEmail });
await row.getByLabel("Can correct invoices").click();
await d.getByText("They can now correct sent invoices").waitFor();
await d.screenshot({ path: `${out}/05 desktop team setting.png`, fullPage: true });
check("Staff member trusted", (await call("GET", "/users")).find((u) => u.id === staff.id)?.can_correct_invoices === true);

// The staff member corrects the sent, unpaid invoice.
const sd = await signedIn(DESKTOP, staffToken);
watch(sd, "desktop staff");
await visit(sd, `/invoices/${unpaid.id}`, "desktop staff on a sent invoice");
check("Staff sees Edit and Add a charge, not Void or credit note", (await sd.getByRole("button", { name: "Edit", exact: true }).count()) === 1 && (await sd.getByRole("button", { name: "Add a charge" }).count()) === 1 && (await sd.getByRole("button", { name: "Void", exact: true }).count()) === 0);
await sd.getByRole("button", { name: "Edit", exact: true }).click();
await sd.waitForTimeout(400);
check("Edit offers Add a charge instead, for only adding something", await sheet(sd).getByText(/Only adding something/).isVisible());
await sd.screenshot({ path: `${out}/06 desktop staff correct.png` });
await sheet(sd).getByRole("button", { name: "Void and make a corrected copy" }).click();
await sd.waitForURL(/\/invoices\/[0-9a-f-]+\/edit$/);
check("Staff lands on the corrected draft to fix", true);
check("The old invoice is void", (await call("GET", `/invoices/${unpaid.id}`)).status === "void");
const bell = await call("GET", "/notifications");
check("Admin is told about the correction", (bell.items ?? bell).some((n) => n.kind === "invoice_corrected" && n.params?.old === unpaid.invoice_number));
await d.goto(base + "/invoices", { waitUntil: "networkidle" });
await d.getByRole("button", { name: /Notifications/ }).first().click().catch(() => {});
await d.waitForTimeout(700);
await d.screenshot({ path: `${out}/07 desktop admin told.png` });
await d.keyboard.press("Escape");

// ---------- 3. A voided invoice: Make a copy ----------
await visit(d, `/invoices/${voided.id}`, "desktop void invoice");
await d.getByRole("button", { name: "Make a copy" }).click();
await d.waitForURL(/\/invoices\/[0-9a-f-]+\/edit$/);
check("Make a copy opens a new draft with the same line", (await d.locator("input[value='Office cleaning, November'], textarea").count()) > 0 || (await d.getByText("Office cleaning, November").count()) > 0);
await d.screenshot({ path: `${out}/08 desktop copy of void.png` });

// ---------- Customer: statement and timeline ----------
await visit(d, `/customers/${customer.id}/statement`, "desktop statement");
check("Statement lists the debit notes", (await d.getByText("Debit note", { exact: false }).count()) >= 2);
await d.screenshot({ path: `${out}/09 desktop statement.png`, fullPage: true });
await visit(d, `/customers/${customer.id}`, "desktop customer");
check("Timeline shows the debit notes", (await d.getByText(/Debit note DN-\d+ on/).count()) >= 2);

// ---------- Phone ----------
const m = await signedIn(PHONE, admin);
watch(m, "phone admin");
await visit(m, `/invoices/${paid.id}`, "phone invoice with debit note");
await m.screenshot({ path: `${out}/10 phone invoice with debit note.png`, fullPage: true });
await m.getByRole("button", { name: "Add a charge" }).click();
await m.waitForTimeout(500);
await sheet(m).getByRole("button", { name: /Add another line/ }).click();
check("phone add-a-charge sheet: no sideways scroll", await noSideways(m));
await m.screenshot({ path: `${out}/11 phone add a charge.png` });
await m.keyboard.press("Escape");
await visit(m, "/invoices", "phone invoices");
await visit(m, `/customers/${customer.id}/statement`, "phone statement");
await m.screenshot({ path: `${out}/12 phone statement.png`, fullPage: true });
await visit(m, "/settings?tab=team", "phone team settings");
await m.screenshot({ path: `${out}/13 phone team.png`, fullPage: true });
const sm = await signedIn(PHONE, staffToken);
watch(sm, "phone staff");
await visit(sm, `/invoices/${paid.id}`, "phone staff on invoice");
check("Trusted staff can void the debit note (shown)", (await sm.getByTestId("debit-notes").getByRole("button", { name: "Void" }).count()) === 1);

// ---------- Untrusted again ----------
await call("PUT", `/users/${staff.id}/invoice-corrections`, { allowed: false });
await sd.goto(base + `/invoices/${late.id}`, { waitUntil: "networkidle" });
check("Untrusted staff: no Void on the debit note", (await sd.getByTestId("debit-notes").getByRole("button", { name: "Void" }).count()) === 0);

check("No page errors, console errors or server errors", problems.length === 0, problems.slice(0, 5).join(" | "));
console.log("4xx responses: " + ([...new Set(fourxx)].join(" | ") || "none"));
await browser.close();
const passed = results.filter(Boolean).length;
console.log(`${passed}/${results.length} passed. Screenshots: ${out}`);
