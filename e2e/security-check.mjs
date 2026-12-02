// Two-step sign-in and signed-in devices, end to end in Chrome (desktop and
// phone), against local dev servers started with MFA_ENFORCE=true. Local
// only: changes the demo company (and resets the demo admin's two-step
// sign-in at the end so it can be tried by hand).
import { createRequire } from "node:module";
import crypto from "node:crypto";
import fs from "node:fs";
import { execFileSync } from "node:child_process";
const require = createRequire(import.meta.url);
const { chromium } = require("C:/Users/Admin/AppData/Roaming/npm/node_modules/@playwright/cli/node_modules/playwright-core");

const base = "http://localhost:5173";
const api = "http://localhost:8000/api/v1";
const ADMIN = { email: "demo.admin@example.com", password: "DemoPass-2026" };
const stamp = new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-");
const out = `C:/Users/Admin/Downloads/YGT certification/security ${stamp}`;
fs.mkdirSync(out, { recursive: true });
const apiLog = `${process.env.TEMP}/ygt-sec-api.log`;
const results = [];
const check = (name, ok, detail = "") => {
  results.push(ok);
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? `  (${detail})` : ""}`);
};

// ---------- An authenticator app, in a few lines (RFC 6238) ----------
function base32(secret) {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const ch of secret.replace(/\s|=/g, "").toUpperCase()) bits += alphabet.indexOf(ch).toString(2).padStart(5, "0");
  return Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
}
function totp(secret, offsetSteps = 0) {
  const step = Math.floor(Date.now() / 1000 / 30) + offsetSteps;
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const digest = crypto.createHmac("sha1", base32(secret)).update(counter).digest();
  const offset = digest[digest.length - 1] & 0x0f;
  return String((digest.readUInt32BE(offset) & 0x7fffffff) % 1e6).padStart(6, "0");
}
const used = new Set();
function freshCode(secret) {
  // A code works once: take the next step's if this one was used.
  for (let i = 0; i < 3; i++) {
    const c = totp(secret, i);
    if (!used.has(c)) {
      used.add(c);
      return c;
    }
  }
  throw new Error("no fresh code");
}
async function emailCode(email, after) {
  const pattern = new RegExp(`sign-in code for ${email.replace(/[.+]/g, "\\$&")} is (\\d{6})`, "g");
  for (let i = 0; i < 60; i++) {
    const codes = [...fs.readFileSync(apiLog, "utf8").matchAll(pattern)].map((m) => m[1]);
    if (codes.length > after) return codes.at(-1);
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error("no emailed code in the API log");
}
const countEmailCodes = (email) => [...fs.readFileSync(apiLog, "utf8").matchAll(new RegExp(`sign-in code for ${email.replace(/[.+]/g, "\\$&")} is`, "g"))].length;

// Local demo data only: the demo admin starts (and ends) without two-step sign-in.
function resetDemo() {
  execFileSync("C:/Users/Admin/ygt-local/pgsql/bin/psql.exe", ["-h", "localhost", "-p", "5433", "-U", "postgres", "-d", "ygt_inv", "-qc",
    "update users set mfa_secret=null, mfa_pending_secret=null, mfa_enabled_at=null, mfa_last_step=null, mfa_recovery_codes=null, mfa_failures=0, mfa_locked_until=null, mfa_setup_due_at=null where email='demo.admin@example.com'; " +
    "delete from user_devices where user_id=(select id from users where email='demo.admin@example.com'); " +
    "update company_settings set require_mfa_all=false where id=(select company_id from users where email='demo.admin@example.com');"]);
}
resetDemo();

const browser = await chromium.launch({ channel: "chrome", headless: true });
const DESKTOP = { viewport: { width: 1440, height: 900 } };
const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };
const problems = [];
const expected4xx = [];
function watch(page, label) {
  page.on("pageerror", (e) => problems.push(`${label} page error: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && !/status of 4\d\d/.test(m.text()) && problems.push(`${label} console: ${m.text()}`));
  page.on("response", (r) => {
    const path = r.url().replace(/^https?:\/\/[^/]+/, "");
    if (r.status() >= 500) problems.push(`${label} ${r.status()} ${r.request().method()} ${path}`);
    else if (r.status() >= 400 && !/\/@fs\//.test(path)) expected4xx.push(`${label} ${r.status()} ${r.request().method()} ${path}`);
  });
}
const noSideways = (page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
async function newPage(options, label) {
  const ctx = await browser.newContext(options);
  await ctx.addInitScript(() => localStorage.setItem("ygt-tour-done", "1"));
  const page = await ctx.newPage();
  watch(page, label);
  return page;
}
async function signIn(page, who) {
  await page.goto(base + "/login", { waitUntil: "networkidle" });
  await page.locator("#email").fill(who.email);
  await page.locator("#password").fill(who.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

// ---------- 1. The owner signs in: setting up two-step sign-in comes first ----------
const d = await newPage(DESKTOP, "desktop owner");
await signIn(d, ADMIN);
await d.getByText("Protect your account").waitFor();
check("Owner without two-step sign-in: the setup screen comes first", await d.getByTestId("mfa-qr").isVisible());
check("desktop setup screen: no sideways scroll", await noSideways(d));
check("Set up later is offered, with 14 days left", (await d.getByRole("button", { name: "Set up later (14 days left)" }).count()) === 1);
await d.screenshot({ path: `${out}/01 desktop setup.png`, fullPage: true });
const apiStatus = () => d.evaluate(async (apiBase) => (await fetch(`${apiBase}/customers`, { headers: { Authorization: `Bearer ${localStorage.getItem("access_token")}` } })).status, api);
check("During the 14 days YGT works as normal", (await apiStatus()) === 200);
await d.getByTestId("mfa-later").click();
await d.getByText(/Set up two-step sign-in by/).waitFor();
check("Set up later: into YGT, with a reminder of the date", true);
await d.screenshot({ path: `${out}/01b desktop later banner.png` });
// The 14 days pass (moved back in the local database): required now.
execFileSync("C:/Users/Admin/ygt-local/pgsql/bin/psql.exe", ["-h", "localhost", "-p", "5433", "-U", "postgres", "-d", "ygt_inv", "-qc",
  "update users set mfa_setup_due_at = now() - interval '15 days' where email='demo.admin@example.com'"]);
await d.reload({ waitUntil: "networkidle" });
await d.getByText("The 14 days to set it up have passed").waitFor();
check("After 14 days: no Set up later, and the API refuses everything else", (await d.getByTestId("mfa-later").count()) === 0 && (await apiStatus()) === 403);
await d.screenshot({ path: `${out}/01c desktop overdue.png` });
await d.getByRole("button", { name: "Show the key" }).click();
const secret = (await d.getByTestId("mfa-secret").textContent()).replace(/\s/g, "");
await d.getByTestId("mfa-code").fill(freshCode(secret));
await d.getByTestId("recovery-codes").waitFor();
const recovery = (await d.getByTestId("recovery-codes").locator("li").allTextContents()).map((s) => s.trim());
check("Turned on: 10 recovery codes shown once", recovery.length === 10);
await d.screenshot({ path: `${out}/02 desktop recovery codes.png`, fullPage: true });
check("Done stays off until they say they've saved the codes", await d.getByRole("button", { name: "Done" }).isDisabled());
await d.getByLabel("I've saved my recovery codes somewhere safe").check();
await d.getByRole("button", { name: "Done" }).click();
await d.waitForURL((u) => !u.pathname.startsWith("/login"));
await d.waitForTimeout(1200);
check("Then into YGT as normal", (await d.getByText("Protect your account").count()) === 0 && (await d.locator("aside, nav").count()) > 0);

// ---------- Security page ----------
await d.goto(base + "/security", { waitUntil: "networkidle" });
await d.waitForTimeout(600);
check("Security page: two-step on, this device listed", (await d.getByText("On", { exact: true }).count()) === 1 && (await d.getByText("This device").count()) === 1);
check("desktop security page: no sideways scroll", await noSideways(d));
check("Owner can't turn it off (required)", (await d.getByRole("button", { name: "Turn it off" }).count()) === 0);
await d.screenshot({ path: `${out}/03 desktop security.png`, fullPage: true });

// ---------- 2. Next sign-in: a code after the password ----------
const d2 = await newPage(DESKTOP, "desktop owner again");
await signIn(d2, ADMIN);
await d2.getByText("Enter your code").waitFor();
check("Right password: now the code step", await d2.getByTestId("mfa-code").isVisible());
await d2.screenshot({ path: `${out}/04 desktop code step.png` });
await d2.getByLabel("Remember this device for 30 days").uncheck();
await d2.getByTestId("mfa-code").fill(totp(secret) === "000000" ? "111111" : "000000");
await d2.getByRole("alert").waitFor();
check("A wrong code is refused, and they stay on the code step", (await d2.getByRole("alert").textContent()).includes("isn't right") && d2.url().includes("/login"));
await d2.getByTestId("mfa-code").fill(freshCode(secret));
await d2.waitForURL((u) => !u.pathname.startsWith("/login"));
check("Right code: signed in", true);

// ---------- Phone: the emailed backup code, and a recovery code ----------
const m = await newPage(PHONE, "phone owner");
await signIn(m, ADMIN);
await m.getByText("Enter your code").waitFor();
check("phone code step: no sideways scroll", await noSideways(m));
await m.screenshot({ path: `${out}/05 phone code step.png`, fullPage: true });
const before = countEmailCodes(ADMIN.email);
await m.getByRole("button", { name: "Email me a code instead" }).click();
await m.getByText("Check your email").waitFor();
await m.getByTestId("mfa-code").fill(await emailCode(ADMIN.email, before));
await m.waitForURL((u) => !u.pathname.startsWith("/login"));
check("Email backup code signs him in on the phone", true);
const m2 = await newPage(PHONE, "phone owner 2");
await signIn(m2, ADMIN);
await m2.getByText("Enter your code").waitFor();
await m2.getByRole("button", { name: "Use a recovery code" }).click();
await m2.getByTestId("mfa-code").fill(recovery[0]);
await m2.getByRole("button", { name: "Continue" }).click();
await m2.waitForURL((u) => !u.pathname.startsWith("/login"));
check("A recovery code signs in once", true);
await m2.goto(base + "/security", { waitUntil: "networkidle" });
await m2.waitForTimeout(600);
check("phone security page: no sideways scroll", await noSideways(m2));
check("9 recovery codes left", (await m2.getByText("9 recovery codes left.").count()) === 1);
await m2.screenshot({ path: `${out}/06 phone security.png`, fullPage: true });

// ---------- Devices: sign out everywhere else ----------
await d.reload({ waitUntil: "networkidle" });
await d.waitForTimeout(600);
const deviceRows = await d.getByTestId("devices").locator("li").count();
check("Desktop lists every signed-in browser", deviceRows >= 3, `${deviceRows} devices`);
d.once("dialog", (dialog) => dialog.accept());
await d.getByRole("button", { name: "Sign out everywhere else" }).click();
await d.getByText("Signed out everywhere else").waitFor();
await d.waitForTimeout(600);
check("Only this device is left", (await d.getByTestId("devices").locator("li").count()) === 1);
// The phone's session ends: its next refresh is refused, and it's back at sign-in.
await m.evaluate(() => localStorage.setItem("access_token", "expired"));
await m.goto(base + "/customers", { waitUntil: "networkidle" });
await m.waitForTimeout(800);
check("The phone was signed out", m.url().includes("/login"), m.url());

// ---------- 3. Require it for everyone; a staff member sets it up; the admin resets it ----------
const adminToken = await d.evaluate(() => localStorage.getItem("access_token"));
const call = async (method, path, body) => {
  const res = await fetch(api + path, { method, headers: { Authorization: `Bearer ${adminToken}`, "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
  return res.status === 204 ? null : res.json();
};
const staffEmail = `nandi.${Date.now().toString(36)}@example.com`;
const staff = await call("POST", "/users", { email: staffEmail, password: "Correct-Horse-9", full_name: "Nandi Staff", role: "staff" });
await d.goto(base + "/security", { waitUntil: "networkidle" });
await d.getByTestId("require-mfa-all").click();
await d.getByRole("button", { name: "Yes, require it" }).click();
await d.getByText("Two-step sign-in is now required for everyone").waitFor();
await d.screenshot({ path: `${out}/07 desktop require for everyone.png`, fullPage: true });
const s = await newPage(PHONE, "phone staff");
await signIn(s, { email: staffEmail, password: "Correct-Horse-9" });
await s.getByText("Protect your account").waitFor();
check("Staff: asked at sign-in (phone), Set up later offered", await s.getByText("Your company asks everyone").isVisible() && (await s.getByTestId("mfa-later").count()) === 1);
check("phone setup screen: no sideways scroll", await noSideways(s));
await s.screenshot({ path: `${out}/08 phone staff setup.png`, fullPage: true });
await s.getByRole("button", { name: "Show the key" }).click();
const staffSecret = (await s.getByTestId("mfa-secret").textContent()).replace(/\s/g, "");
await s.getByTestId("mfa-code").fill(freshCode(staffSecret));
await s.getByTestId("recovery-codes").waitFor();
await s.getByLabel("I've saved my recovery codes somewhere safe").check();
await s.getByRole("button", { name: "Done" }).click();
await s.waitForTimeout(1000);
check("Staff set up and in", (await s.getByText("Protect your account").count()) === 0);

await d.goto(base + "/settings?tab=team", { waitUntil: "networkidle" });
await d.waitForTimeout(600);
const row = d.locator("li", { hasText: staffEmail });
check("Team shows who has two-step on", (await row.getByText("2-step on").count()) === 1);
check("desktop team page: no sideways scroll", await noSideways(d));
d.once("dialog", (dialog) => dialog.accept());
await row.getByRole("button", { name: "Reset 2-step" }).click();
await d.getByText("Nandi Staff's two-step sign-in was reset").waitFor();
await d.waitForTimeout(600);
check("Reset: the badge says off", (await d.locator("li", { hasText: staffEmail }).getByText("2-step off").count()) === 1);
await d.screenshot({ path: `${out}/09 desktop team.png`, fullPage: true });
const ownerRow = d.locator("li", { hasText: ADMIN.email });
check("No reset button for the owner (YGT support does that)", (await ownerRow.getByRole("button", { name: "Reset 2-step" }).count()) === 0);

// ---------- Tidy up: back to optional, demo admin without two-step ----------
await call("PATCH", "/settings", { require_mfa_all: false });
await call("PATCH", `/users/${staff.id}`, { is_active: false });

check("No page errors, console errors or server errors", problems.length === 0, problems.slice(0, 5).join(" | "));
console.log("4xx (expected: wrong codes, the setup wall, the signed-out phone): " + ([...new Set(expected4xx.map((x) => x.replace(/[0-9a-f-]{36}/g, "<id>")))].join(" | ") || "none"));
await browser.close();
resetDemo();
console.log(`${results.filter(Boolean).length}/${results.length} passed. Screenshots: ${out}`);
