// Subcontractors (Scale plan), end to end on a LOCAL YGT:
// Blackwood's side on desktop (add a subcontractor, a document, offer a job
// to two people, see it on the project, confirm the finished work) and the
// subcontractor's side on a phone from their private link (accept, post
// progress with a photo, mark done). Every page at desktop and phone size,
// no sideways scroll, no errors. A Grow company doesn't see the tab.
import fs from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || "C:/Users/Admin/AppData/Roaming/npm/node_modules/@playwright/cli/node_modules/playwright-core");

const base = "http://localhost:5173";
const api = "http://localhost:8000/api/v1";
const out = `C:/Users/Admin/Downloads/YGT certification/subcontractors ${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-")}`;
fs.mkdirSync(out, { recursive: true });
const results = [];
const check = (name, ok, detail = "") => {
  results.push(ok);
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? `  (${detail})` : ""}`);
};
const day = (n) => new Date(Date.now() + n * 864e5).toLocaleDateString("en-CA");
const run = Date.now().toString(36).slice(-4);

const login = await (await fetch(api + "/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email: "demo.admin@example.com", password: "DemoPass-2026" }) })).json();
const H = { Authorization: `Bearer ${login.access_token}`, "Content-Type": "application/json" };
const call = async (method, path, body) => {
  const res = await fetch(api + path, { method, headers: H, body: body && JSON.stringify(body) });
  return res.status === 204 ? null : res.json();
};

// ---------- Seed: one subcontractor with an expired and an expiring document, and a project ----------
const seeded = await call("POST", "/subcontractors", { name: `Lerato Electrical ${run}`, contact_name: "Lerato", phone: "072 111 2233", email: `lerato.${run}@example.com`, trade: "Electrical", areas: "Polokwane, Seshego", rates: "R520 a day" });
for (const [kind, expires] of [["coida", day(-3)], ["tax_clearance", day(12)]]) {
  const form = new FormData();
  form.append("kind", kind);
  form.append("expires_on", expires);
  await fetch(`${api}/subcontractors/${seeded.id}/documents`, { method: "POST", headers: { Authorization: H.Authorization }, body: form });
}
const customers = await call("GET", "/customers?limit=5");
const customerId = (customers.items ?? customers)[0].id;
const deal = await call("POST", "/deals", { title: `Mokoena house renovation ${run}`, customer_id: customerId, stage: "won", value: "250000" });

const browser = await chromium.launch({ channel: "chrome", headless: true });
const DESKTOP = { viewport: { width: 1440, height: 900 } };
const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };

function watch(page, label, problems) {
  page.on("pageerror", (e) => problems.push(`${label} page error: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && problems.push(`${label} console: ${m.text()}`));
  page.on("response", (r) => r.status() >= 400 && problems.push(`${label} ${r.status()} ${r.request().method()} ${r.url().replace(/\/sub\/[^/]+/, "/sub/<token>")}`));
}
async function signedIn(options, token = login) {
  const ctx = await browser.newContext(options);
  await ctx.addInitScript(([a, r]) => {
    localStorage.setItem("access_token", a);
    localStorage.setItem("refresh_token", r);
    localStorage.setItem("ygt-tour-done", "1");
  }, [token.access_token, token.refresh_token]);
  return ctx;
}
const noSideways = (page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
async function visit(page, path, name) {
  const res = await page.goto(base + path, { waitUntil: "networkidle" });
  await page.waitForTimeout(500);
  const wide = !(await noSideways(page));
  check(`${name}: HTTP 200, no sideways scroll`, res.status() === 200 && !wide, wide ? "scrolls sideways" : "");
  return res;
}

const problems = [];

// Locally there's no mail server: the API writes each sign-in code to its log.
const apiLog = `${process.env.TEMP}/ygt-api.log`;
const seenCodes = new Set();
async function codeFor(email) {
  const pattern = new RegExp(`sign-in code for ${email.replace(/[.+]/g, "\\$&")} is (\\d{6})`, "g");
  for (let i = 0; i < 60; i++) {
    const found = [...fs.readFileSync(apiLog, "utf8").matchAll(pattern)].map((x) => x[1]).filter((c) => !seenCodes.has(c));
    if (found.length) {
      seenCodes.add(found.at(-1));
      return found.at(-1);
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`no sign-in code for ${email} in the API log`);
}

// ---------- Blackwood, desktop ----------
const desk = await signedIn(DESKTOP);
const d = await desk.newPage();
watch(d, "desktop", problems);
await visit(d, "/subcontractors", "desktop /subcontractors");
check("Subcontractors is in the menu", (await d.locator("a[href='/subcontractors']").count()) > 0);
check("Seeded subcontractor listed with an expired-document warning", await d.getByText(`Lerato Electrical ${run}`).isVisible() && (await d.getByText(/1 document expired/).count()) > 0);
await d.screenshot({ path: `${out}/01 desktop list.png`, fullPage: true });

// Add a subcontractor through the app.
await d.getByRole("button", { name: "Add subcontractor" }).click();
await d.waitForTimeout(400); // sheets focus their first field 220 ms after opening

const sheet = d.getByRole("dialog");
await sheet.getByLabel("Business or person's name").fill(`Thabo Plumbing ${run}`);
await sheet.getByLabel("Trade").fill("Plumbing");
await sheet.getByLabel("Areas they work in").fill("Polokwane, Mokopane");
await sheet.getByLabel("Contact person").fill("Thabo");
await sheet.getByLabel("Mobile number").fill("082 555 0101");
await sheet.getByLabel("Email").fill(`thabo.${run}@example.com`);
await sheet.getByLabel("Rates").fill("R450 a day");
await d.screenshot({ path: `${out}/02 desktop add subcontractor.png` });
await sheet.getByRole("button", { name: "Save" }).click();
await d.getByText(`Thabo Plumbing ${run}`).waitFor();
check("New subcontractor appears in the list", true);

// Their page: add a document.
await d.getByText(`Thabo Plumbing ${run}`).click();
await d.waitForURL(/\/subcontractors\/[0-9a-f-]+$/);
const thaboId = d.url().split("/").pop();
await d.waitForTimeout(400);
check("desktop subcontractor page: no sideways scroll", await noSideways(d));
await d.getByRole("button", { name: "Add document" }).click();
await d.waitForTimeout(400); // sheets focus their first field 220 ms after opening

await d.getByRole("dialog").locator("select").selectOption("cidb");
await d.getByRole("dialog").getByLabel("Grade").fill("3CE");
await d.getByRole("dialog").getByLabel(/Expires on/).fill(day(200));
await d.getByRole("dialog").getByRole("button", { name: "Save" }).click();
await d.getByText("CIDB grading 3CE").waitFor();
check("CIDB document added with its expiry date", await d.getByText(/Valid until/).isVisible());
await d.screenshot({ path: `${out}/03 desktop subcontractor page.png`, fullPage: true });

// Offer a job to both, on the project.
await d.goto(base + "/subcontractors", { waitUntil: "networkidle" });
await d.getByRole("button", { name: "Offer a job" }).first().click();
await d.waitForTimeout(400); // sheets focus their first field 220 ms after opening

const offer = d.getByRole("dialog");
await offer.getByText(`Thabo Plumbing ${run}`).click();
await offer.getByText(`Lerato Electrical ${run}`).click();
await offer.getByLabel("What's the job?").fill("Bathroom first fix");
await offer.getByLabel("Project").selectOption({ label: `Mokoena house renovation ${run}` });
await offer.getByLabel("Scope of work").fill("Supply and fit water lines for 2 bathrooms. Materials on site.");
await offer.getByLabel("Site address").fill("4 Hospital Street, Polokwane");
await offer.getByLabel("Starts").fill(day(3));
await offer.getByLabel("Amount agreed with them").fill("8500");
await d.screenshot({ path: `${out}/04 desktop offer a job.png` });
await offer.getByRole("button", { name: /Offer to 2 subcontractors/ }).click();
await d.getByText("Job offered to 2 subcontractors").waitFor();
const waLinks = await d.getByRole("dialog").locator("a[href^='https://wa.me/']").evaluateAll((as) => as.map((a) => a.href));
check("Offer sent: WhatsApp buttons ready for both, with SA numbers", waLinks.length === 2 && waLinks.some((h) => h.includes("wa.me/27825550101")) && waLinks.every((h) => h.includes("%2Fsub%2F")), waLinks.length + " links");
await d.screenshot({ path: `${out}/05 desktop offer sent.png` });
await d.getByRole("dialog").getByRole("button", { name: "Done" }).click();

// The project shows the work.
await visit(d, `/deals/${deal.id}`, "desktop project page");
check("Project page lists both offers", (await d.getByText("Bathroom first fix").count()) === 2);
await d.screenshot({ path: `${out}/06 desktop project.png`, fullPage: true });

// ---------- Thabo, on his phone: signs in from the company's link ----------
const sub = await call("GET", `/subcontractors/${thaboId}`);
const thaboEmail = `thabo.${run}@example.com`;
const portalPath = new URL(sub.link_url).pathname;
const phone = await browser.newContext(PHONE);
const m = await phone.newPage();
watch(m, "phone sub site", problems);
await visit(m, portalPath, "phone sign-in from the link");
check("The link greets him and offers to email his code", await m.getByText("Hi Thabo").isVisible() && (await m.getByRole("button", { name: /Email my code to th/ }).count()) === 1);
await m.screenshot({ path: `${out}/07a phone sign-in from link.png`, fullPage: true });
await m.getByRole("button", { name: /Email my code to th/ }).click();
await m.getByTestId("sub-code").waitFor();
check("Code screen: masked email, no email typed", await m.getByText(/th•••@example\.com/).isVisible());
await m.screenshot({ path: `${out}/07b phone enter code.png`, fullPage: true });
await m.getByTestId("sub-code").fill("000000");
await m.getByRole("alert").waitFor();
check("A wrong code is refused", (await m.getByRole("alert").textContent()).includes("isn't right"));
await m.getByTestId("sub-code").fill(await codeFor(thaboEmail));
await m.waitForURL(/\/sub\/jobs$/);
await m.waitForTimeout(600);
check("Signed in: his jobs page, no sideways scroll", await noSideways(m));
check("Jobs page shows his offer, not the client or the other subcontractor", (await m.getByText("Bathroom first fix").count()) === 1 && !(await m.content()).includes("Mokoena") && !(await m.content()).includes("Lerato"));
check("Bottom tabs: Jobs, History, Account, with 1 new offer", (await m.getByRole("navigation").last().getByRole("link").count()) === 3 && (await m.getByRole("navigation").last().getByText("1").count()) === 1);
await m.screenshot({ path: `${out}/07 phone jobs.png`, fullPage: true });
await m.getByRole("link", { name: /Bathroom first fix/ }).click();
await m.waitForURL(/\/sub\/jobs\/[0-9a-f-]+$/);
const bathroomPath = new URL(m.url()).pathname;
check("Offer page: amount, site with map, scope, Accept and Decline", (await m.getByText(/8\s?500/).count()) > 0 && (await m.getByRole("link", { name: "Map" }).count()) === 1 && (await m.getByRole("button", { name: "Accept" }).count()) === 1);
await m.screenshot({ path: `${out}/07c phone offer.png`, fullPage: true });
await m.getByRole("button", { name: "Accept" }).click();
await m.getByText("Accepted. It's on your list under way.").waitFor();
check("Accepted: the job is under way", (await m.getByText("Under way").count()) > 0);
await m.getByRole("button", { name: "Add progress" }).click();
await m.getByRole("button", { name: "50%" }).click();
await m.getByLabel("Note").fill("Pipes in for bathroom 1");
// A real photo: a screenshot of this very page.
const photo = await m.screenshot();
await m.locator("input[type=file]").setInputFiles({ name: "site.png", mimeType: "image/png", buffer: photo });
await m.locator("img[alt='']").first().waitFor();
await m.screenshot({ path: `${out}/08 phone progress.png`, fullPage: true });
await m.getByRole("button", { name: "Send update" }).click();
await m.getByText("Update sent").waitFor();
await m.locator("img[alt='Photo from site']").first().waitFor();
const thumbs = await m.locator("img[alt='Photo from site']").count();
check("Progress at 50% with the photo shows on his job", (await m.getByText("50%").count()) > 0 && thumbs === 1, `${thumbs} photo`);
check("phone job page after update: no sideways scroll", await noSideways(m));
check("Call and WhatsApp the company from the job", (await m.getByRole("link", { name: "Call" }).count()) === 1 && (await m.getByRole("link", { name: "WhatsApp" }).count()) === 1);
await m.getByRole("button", { name: "Mark as done" }).click();
await m.getByRole("button", { name: "Mark as done" }).last().click();
await m.getByText("You've marked this as done").waitFor();
check("Marked as done: waiting for Blackwood to check", true);
await m.screenshot({ path: `${out}/09 phone done.png`, fullPage: true });

// ---------- Blackwood confirms ----------
await visit(d, "/subcontractors?tab=jobs", "desktop jobs tab");
check("Jobs tab flags the jobs to confirm", (await d.getByTitle(/jobs? to confirm/).count()) === 1);
await d.getByRole("button", { name: new RegExp(`Bathroom first fix.*Thabo Plumbing ${run}`) }).click();
const job = d.getByRole("dialog");
await job.getByText("Pipes in for bathroom 1").waitFor();
await d.waitForTimeout(800);
check("Job shows his note and photo to Blackwood", (await job.locator("img[alt='Photo from site']").count()) === 1);
await d.screenshot({ path: `${out}/10 desktop job to confirm.png` });
await job.getByRole("button", { name: "Confirm it's done" }).click();
await job.getByText("Confirmed").first().waitFor();
check("Blackwood confirmed the job", true);
const bell = await call("GET", "/notifications");
const items = bell.items ?? bell;
check("Blackwood was notified of the acceptance, progress and finish", ["accepted", "progress", "completed"].every((e) => items.some((n) => n.kind === "subcontract" && n.params?.event === e && n.params?.job === "Bathroom first fix")));
const calendar = await call("GET", `/activities?deal_id=${deal.id}`);
check("Accepted job went on the calendar and is now ticked off", (calendar.items ?? calendar).some((a) => a.subject.startsWith(`Thabo Plumbing ${run}`) && a.done));

// ---------- Every page at phone size, signed in ----------
const deskPhone = await signedIn(PHONE);
const p = await deskPhone.newPage();
watch(p, "phone app", problems);
for (const [path, name] of [["/subcontractors", "phone /subcontractors"], ["/subcontractors?tab=jobs", "phone jobs tab"], [`/subcontractors/${thaboId}`, "phone subcontractor page"], [`/deals/${deal.id}`, "phone project page"]]) {
  await visit(p, path, name);
  await p.screenshot({ path: `${out}/11 ${name.replace(/\//g, "")}.png`, fullPage: true });
}
await p.goto(base + "/subcontractors", { waitUntil: "networkidle" });
await p.getByRole("button", { name: "Offer a job" }).first().click();
await p.waitForTimeout(500);
check("phone offer sheet: no sideways scroll", await noSideways(p));
await p.screenshot({ path: `${out}/12 phone offer sheet.png` });
await visit(p, "/subcontractors?tab=jobs", "phone jobs tab again");

// ---------- A Grow company doesn't get it ----------
const email = `grow.${run}@example.com`;
const reg = await (await fetch(api + "/auth/register", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ company_name: `Grow Co ${run}`, full_name: "Grow Owner", email, password: "Correct-Horse-9", plan: "grow", business_address: "12 Church Street, Polokwane, 0700", accept_terms: true }) })).json();
await fetch(api + "/auth/me", { method: "PATCH", headers: { Authorization: `Bearer ${reg.access_token}`, "Content-Type": "application/json" }, body: JSON.stringify({ tour_completed: true }) });
const grow = await signedIn(DESKTOP, reg);
const g = await grow.newPage();
await g.goto(base + "/", { waitUntil: "networkidle" });
await g.waitForTimeout(800);
check("Grow: no Subcontractors in the menu", (await g.locator("a[href='/subcontractors']").count()) === 0);
await g.goto(base + "/subcontractors", { waitUntil: "networkidle" });
await g.waitForTimeout(800);
check("Grow: the page says it's part of Scale", await g.getByText("Part of the Scale plan").isVisible());
await g.screenshot({ path: `${out}/13 grow plan notice.png` });

// ---------- Tasks: Blackwood gives tasks, Thabo ticks them off, the giver tracks them ----------
await d.goto(base + `/subcontractors/${thaboId}`, { waitUntil: "networkidle" });
await d.getByRole("button", { name: "Offer a job" }).first().click();
await d.waitForTimeout(400);
const t1 = d.getByRole("dialog");
await t1.getByLabel("What's the job?").fill("Kitchen plumbing");
await t1.getByLabel("Starts").fill(day(1));
await t1.getByLabel("New task").fill("Move the sink waste");
await t1.getByLabel("Due date (optional)").fill(day(2));
await t1.getByRole("button", { name: "Add task" }).click();
await t1.getByLabel("New task").fill("Fit dishwasher valve");
await t1.getByLabel("New task").press("Enter");
check("Offer sheet lists the two tasks before sending", (await t1.getByText("Move the sink waste").count()) === 1 && (await t1.getByText("Fit dishwasher valve").count()) === 1);
await d.screenshot({ path: `${out}/16 desktop offer with tasks.png` });
await t1.getByRole("button", { name: "Offer the job" }).click();
await d.getByText("Job offered").first().waitFor();
await d.getByRole("dialog").getByRole("button", { name: "Done" }).click();

await m.goto(base + "/sub/jobs", { waitUntil: "networkidle" });
await m.getByRole("link", { name: /Kitchen plumbing/ }).click();
await m.waitForURL(/\/sub\/jobs\/[0-9a-f-]+$/);
const kitchenPath = new URL(m.url()).pathname;
const tasksShown = await m.getByText("2 tasks on this job:").waitFor({ timeout: 8000 }).then(() => true, async () => {
  await m.screenshot({ path: `${out}/debug kitchen offer.png`, fullPage: true });
  return false;
});
check("Offer on his phone lists the tasks", tasksShown, tasksShown ? "" : m.url());
await m.getByRole("button", { name: "Accept" }).click();
await m.getByText("0/2 tasks done").waitFor();
check("Mark as done is blocked while tasks are open", await m.getByRole("button", { name: "Mark as done" }).isDisabled());
await m.getByRole("button", { name: /Move the sink waste/ }).click();
await m.getByLabel("Note (optional)").fill("Moved 300mm left");
await m.locator("input[type=file]").first().setInputFiles({ name: "sink.png", mimeType: "image/png", buffer: await m.screenshot() });
await m.locator("li img").first().waitFor();
await m.screenshot({ path: `${out}/17 phone tick a task.png`, fullPage: true });
await m.getByRole("button", { name: "Mark task done" }).click();
await m.getByText("Task ticked off").waitFor();
await m.waitForTimeout(500);
check("Ticked: 1/2 tasks done and progress 50%", (await m.getByText("1/2 tasks done").count()) === 1 && (await m.getByText("50%").count()) > 0);
check("phone link with tasks: no sideways scroll", await noSideways(m));
await m.screenshot({ path: `${out}/18 phone task done.png`, fullPage: true });

// The person who gave the task sees it, with the photo, and is notified.
const notes = await call("GET", "/notifications");
check("The task giver is notified it's done", (notes.items ?? notes).some((n) => n.params?.event === "task_done" && n.params?.task === "Move the sink waste"));
await d.goto(base + "/subcontractors?tab=jobs", { waitUntil: "networkidle" });
const row = d.getByRole("button", { name: new RegExp(`Kitchen plumbing.*Thabo Plumbing ${run}`) });
check("Jobs list shows 1/2 tasks done", (await row.getByText("1/2 tasks done").count()) === 1);
await row.click();
const sheetT = d.getByRole("dialog");
await sheetT.getByText("Done ", { exact: false }).first().waitFor();
await d.waitForTimeout(800);
check("Job shows the task done, its note, who added it, and the photo", (await sheetT.getByText("Moved 300mm left").count()) > 0 && (await sheetT.getByText(/added by/).count()) === 2 && (await sheetT.locator("img[alt='Photo from site']").count()) === 1);
await d.screenshot({ path: `${out}/19 desktop job tasks.png` });
// Not right: reopen with a reason.
await sheetT.getByRole("button", { name: "Reopen" }).click();
await sheetT.getByLabel("What still needs doing?").fill("Waste pipe is leaking at the joint");
await sheetT.getByRole("button", { name: "Reopen" }).last().click();
await d.getByText("Task reopened").waitFor();
await m.goto(base + kitchenPath, { waitUntil: "networkidle" });
check("Thabo sees the task back on his list, with the reason", (await m.getByText("0/2 tasks done").count()) === 1 && (await m.getByText("Waste pipe is leaking at the joint").count()) > 0);
await m.screenshot({ path: `${out}/20 phone task reopened.png`, fullPage: true });

// The job with tasks on a phone, signed in.
const kitchenJob = (await call("GET", `/subcontract-jobs?supplier_id=${thaboId}&open=true`)).find((j) => j.title === "Kitchen plumbing");
await p.goto(base + `/subcontractors?tab=jobs&job=${kitchenJob.id}`, { waitUntil: "networkidle" });
await p.waitForTimeout(800);
check("phone job sheet with tasks: no sideways scroll", await noSideways(p));
await p.screenshot({ path: `${out}/21 phone job sheet tasks.png` });

// ---------- Moving around his site ----------
await m.getByRole("navigation").last().getByRole("link", { name: "History" }).click();
await m.waitForURL(/\/sub\/history$/);
const historyShown = await m.getByRole("heading", { name: "History" }).waitFor({ timeout: 8000 }).then(() => true, () => false);
if (!historyShown) await m.screenshot({ path: `${out}/debug history.png`, fullPage: true });
check("History tab opens", historyShown, historyShown ? "" : m.url());
await m.screenshot({ path: `${out}/22 phone history.png`, fullPage: true });
await m.getByRole("navigation").last().getByRole("link", { name: "Account" }).click();
await m.waitForURL(/\/sub\/account$/);
await m.getByText(/You're listed as Thabo Plumbing/).waitFor();
check("Account shows his email and the company", (await m.getByText(thaboEmail).count()) >= 1 && (await m.getByText(/You're listed as Thabo Plumbing/).count()) === 1);
check("phone account: no sideways scroll", await noSideways(m));
await m.screenshot({ path: `${out}/23 phone account.png`, fullPage: true });
await m.getByRole("navigation").last().getByRole("link", { name: "Jobs" }).click();
await m.waitForURL(/\/sub\/jobs$/);

// On a computer: types his email at yougt.co.za/sub/sign-in.
const pc = await browser.newContext(DESKTOP);
const w = await pc.newPage();
watch(w, "desktop sub site", problems);
await visit(w, "/login", "desktop staff sign-in");
check("Staff sign-in page links to the subcontractor sign-in", (await w.getByRole("link", { name: "Subcontractor sign-in" }).count()) >= 1);
await w.getByRole("link", { name: "Subcontractor sign-in" }).first().click();
await w.waitForURL(/\/sub\/sign-in$/);
await w.waitForTimeout(400);
check("desktop sub sign-in: no sideways scroll", await noSideways(w));
await w.screenshot({ path: `${out}/24 desktop sub sign-in.png` });
await w.getByTestId("sub-email").fill(thaboEmail);
await w.getByRole("button", { name: "Email me a code" }).click();
await w.getByTestId("sub-code").waitFor();
await w.getByTestId("sub-code").fill(await codeFor(thaboEmail));
await w.waitForURL(/\/sub\/jobs$/);
await w.waitForTimeout(600);
check("Signed in on the computer too: tabs across the top, no sideways scroll", await noSideways(w) && (await w.getByRole("navigation").first().getByRole("link", { name: "History" }).isVisible()));
await w.screenshot({ path: `${out}/25 desktop sub jobs.png`, fullPage: true });
await w.goto(base + kitchenPath, { waitUntil: "networkidle" });
await w.waitForTimeout(600);
check("desktop job page: no sideways scroll", await noSideways(w));
await w.screenshot({ path: `${out}/26 desktop sub job.png`, fullPage: true });

// Sign out everywhere: the phone is signed out too.
await w.goto(base + "/sub/account", { waitUntil: "networkidle" });
await w.getByRole("button", { name: "Sign out on all devices" }).click();
await w.waitForURL(/\/sub\/sign-in$/);
await m.reload({ waitUntil: "networkidle" });
await m.waitForURL(/\/sub\/sign-in$/);
check("Signing out everywhere signs his phone out too", true);

// ---------- The company stops his access ----------
await m.goto(base + portalPath, { waitUntil: "networkidle" });
await m.getByRole("button", { name: /Email my code to th/ }).click();
await m.getByTestId("sub-code").fill(await codeFor(thaboEmail));
await m.waitForURL(/\/sub\/jobs$/);
await call("DELETE", `/subcontractors/${thaboId}/link`);
await m.reload({ waitUntil: "networkidle" });
await m.waitForTimeout(500);
check("Access stopped: the company's jobs are gone from his page", (await m.getByText("Kitchen plumbing").count()) === 0 && (await m.getByText("No jobs yet").count()) === 1);
// Someone else opening the old link (not signed in on that phone).
const off = await (await browser.newContext(PHONE)).newPage();
await off.goto(base + portalPath, { waitUntil: "networkidle" });
check("The old link says it isn't working", await off.getByText("That link isn't working any more").isVisible());
await off.screenshot({ path: `${out}/14 phone link turned off.png` });

await browser.close();
// Expected answers, not faults: a wrong code (401), the signed-out phone (401), the stopped link (404).
const unexpected = problems.filter(
  // (watch() shortens /public/sub/... paths to /public/sub/<token>...)
  (x) => !/(401 POST .*\/public\/sub\/<token>\/verify|401 GET .*\/public\/sub\/<token>$|404 GET .*\/public\/sub\/<token>\/)/.test(x) && !/Failed to load resource: the server responded with a status of 40[14]/.test(x),
);
check("No page errors, console errors or failed requests", unexpected.length === 0, unexpected.slice(0, 6).join(" | "));
console.log(`${results.filter(Boolean).length}/${results.length} passed. Screenshots: ${out}`);
