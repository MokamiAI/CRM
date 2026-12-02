import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import apiClient from "../services/apiClient";
import { announceVerified, useAuth } from "../context/AuthContext";
import { APP_NAME, BrandMark, COMPANY_NAME, DevelopedBy } from "../components/Brand";
import LanguagePicker from "../components/LanguagePicker";
import GlowField from "../components/GlowField";
import { AuthShell, FormError, SwitchLink, TermsLinks } from "./LoginPage";
import { Field } from "../components/ui";
import { errorMessage } from "../utils/format";
import { markArrived, queueWelcome } from "../components/Startup";

// Your business details for the legal pages. Fill these in before going
// live (Paystack checks them when it reviews your account).
export const LEGAL = {
  company: `${COMPANY_NAME} (Pty) Ltd`,
  status: "Private company, registered in South Africa with the Companies and Intellectual Property Commission (CIPC)",
  registration: "K2026/825202/07",
  directors: "Mokami Johannes",
  address: "1929 Vuka Section, Oukasie, Brits, 0250, South Africa",
  phone: "063 670 7123",
  // The same number on WhatsApp, in international form for wa.me links.
  whatsapp: "27636707123",
  email: "johannes@yougt.co.za",
  informationOfficer: "Mokami Johannes",
  vat: "YGT isn't registered for VAT, so no VAT is added; if that changes, we'll tell you before VAT is charged.",
  // Change with TERMS_VERSION (backend core/legal.py): accounts record which version they accepted.
  updated: "30 October 2026",
}
const missing = (value) => value || "[to be added]";

/** The frame for public pages: the header, the page, and the footer links. */
export function PublicShell({ children, narrow = false }) {
  useEffect(markArrived, []);
  return (
    <div className="min-h-[100dvh] bg-white">
      <div className="safe-top mx-auto max-w-6xl px-5 sm:px-6">
        <PublicHeader />
      </div>
      <div className={`mx-auto px-6 ${narrow ? "max-w-3xl" : "max-w-4xl"}`}>
        {children}
        <PublicFooter />
      </div>
    </div>
  );
}

/** The one header every public page shares, the home page's: brand, the
    tabs, language, sign in and the trial. On phones the tabs get their own
    scrolling row under it. Features, pricing and questions live on the home
    page, so elsewhere they link there. */
export function PublicHeader({ className = "" }) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const { pathname } = useLocation();
  const section = (id) => (pathname === "/" ? `#${id}` : `/#${id}`);
  // On phones the tabs scroll sideways: fade the right edge while more
  // tabs are out of sight, so the cut-off one reads as "scroll for more".
  const nav = useRef(null);
  const [more, setMore] = useState(false);
  const measure = () => {
    const el = nav.current;
    if (el) setMore(el.scrollLeft + el.clientWidth < el.scrollWidth - 4);
  };
  useEffect(() => {
    measure();
    // Again whenever the tabs change size: the web font arriving, or a
    // language with longer words.
    const watch = typeof ResizeObserver === "function" ? new ResizeObserver(measure) : null;
    const list = nav.current?.firstElementChild;
    if (watch && list) watch.observe(list);
    window.addEventListener("resize", measure);
    return () => {
      watch?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);
  const links = [
    [section("features"), t("home.nav.features")],
    [section("pricing"), t("home.nav.pricing")],
    [section("faq"), t("home.nav.faq")],
    ["/assessment", t("home.nav.checkup"), true],
    ["/about", t("about.link")],
  ];
  return (
    <header className={`flex flex-wrap items-center gap-3 py-5 ${className}`}>
      <Link to="/" className="flex min-h-10 items-center gap-2.5 rounded-lg [@media(pointer:coarse)]:min-h-11">
        <BrandMark size="sm" />
        <span className="text-[15px] font-semibold tracking-tight text-zinc-900">{APP_NAME}</span>
      </Link>
      <nav
        ref={nav}
        onScroll={measure}
        aria-label={t("home.nav.label")}
        className={`order-last -mx-5 w-[calc(100%+2.5rem)] overflow-x-auto px-5 sm:-mx-6 sm:w-[calc(100%+3rem)] sm:px-6 md:order-none md:mx-0 md:ml-6 md:w-auto md:overflow-visible md:px-0 md:[mask-image:none] ${
          more ? "[mask-image:linear-gradient(to_right,#000_80%,transparent)]" : ""
        }`}
      >
        {/* pr-5: room after the last tab once the row is scrolled to its end. */}
        <ul className="flex w-max gap-5 whitespace-nowrap pr-5 text-sm md:w-auto md:pr-0">
          {links.map(([to, label, accent]) => {
            const current = to === pathname;
            const look = accent
              ? `font-medium text-indigo-700 hover:text-indigo-900 ${current ? "underline decoration-2 underline-offset-8" : ""}`
              : current
                ? "font-medium text-zinc-900"
                : "text-zinc-600 hover:text-zinc-900";
            const box = `inline-flex min-h-9 items-center [@media(pointer:coarse)]:min-h-11 ${look}`;
            return (
              <li key={to}>
                {to.startsWith("#") ? (
                  <a href={to} className={box}>
                    {label}
                  </a>
                ) : (
                  <Link to={to} aria-current={current ? "page" : undefined} className={box}>
                    {label}
                  </Link>
                )}
              </li>
            );
          })}
        </ul>
      </nav>
      <div className="ml-auto flex items-center gap-2 sm:gap-3">
        <LanguagePicker />
        <Link to={user ? "/" : "/login"} className="btn btn-secondary !h-9 !text-sm [@media(pointer:coarse)]:!h-11">
          {t(user ? "about.backToApp" : "login.signIn")}
        </Link>
        {!user && (
          <Link to="/register" className="btn btn-primary hidden !h-9 !text-sm sm:inline-flex">
            {t("home.nav.start")}
          </Link>
        )}
      </div>
      {!user && <PhoneTrialBar />}
    </header>
  );
}

/** Phones have no room for the trial button in the header, so once the
 *  page is scrolled past its opening it waits at the bottom of the screen.
 *  Rendered on <body>: the header's entrance animation leaves a transform
 *  behind, which would pin a fixed bar to the header instead of the screen. */
function PhoneTrialBar() {
  const { t } = useTranslation();
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const check = () => setShown(window.scrollY > 520);
    check();
    window.addEventListener("scroll", check, { passive: true });
    return () => window.removeEventListener("scroll", check);
  }, []);
  return createPortal(
    <div
      className={`safe-bottom fixed inset-x-0 bottom-0 z-30 border-t border-zinc-200/80 bg-white/95 px-4 pt-3 backdrop-blur-md transition-transform duration-300 sm:hidden ${
        shown ? "translate-y-0" : "pointer-events-none translate-y-full"
      }`}
      inert={shown ? undefined : ""}
      data-testid="phone-trial-bar"
    >
      <div className="flex items-center gap-3 pb-3">
        <p className="min-w-0 flex-1 text-xs leading-snug text-zinc-600">{t("home.trialBar.note", { days: 14 })}</p>
        <Link to="/register" className="btn btn-primary !h-11 shrink-0 !px-4 !text-sm">
          {t("home.nav.start")}
        </Link>
      </div>
    </div>,
    document.body
  );
}

/** Room under the footer for the phone trial bar, so it never covers the last links. */
export function TrialBarSpace() {
  const { user } = useAuth();
  return user ? null : <div className="h-20 w-full basis-full sm:hidden" aria-hidden="true" />;
}

export function PublicFooter() {
  const { t } = useTranslation();
  const links = [
    ["/about", t("about.link")],
    ["/assessment", t("home.nav.checkup")],
    ["/contact", t("contact.link")],
    ["/sub/sign-in", t("subs.site.subSignIn")],
    ["/terms", t("legal.terms")],
    ["/privacy", t("legal.privacy")],
    ["/refunds", t("legal.refunds")],
  ];
  return (
    <footer className="safe-bottom mt-12 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-zinc-100 py-6 text-xs text-zinc-500">
      <span>
        © {new Date().getFullYear()} {APP_NAME} · <DevelopedBy />
      </span>
      {links.map(([to, label]) => (
        <Link key={to} to={to} className="inline-flex min-h-9 items-center hover:text-zinc-800 [@media(pointer:coarse)]:min-h-11">
          {label}
        </Link>
      ))}
      <TrialBarSpace />
    </footer>
  );
}

// ---------------------------------------------------------------- contact

const TOPICS = ["sales", "support", "billing", "partnership", "other"];

export function ContactForm({ compact = false }) {
  const { t } = useTranslation();
  const [form, setForm] = useState({ name: "", email: "", phone: "", company: "", topic: "sales", message: "", website: "" });
  const [state, setState] = useState("idle"); // idle | sending | sent
  const [error, setError] = useState("");
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));

  async function submit(e) {
    e.preventDefault();
    setError("");
    setState("sending");
    try {
      await apiClient.post("/public/contact", form);
      setState("sent");
    } catch (err) {
      setError(errorMessage(err, t("contact.failed")));
      setState("idle");
    }
  }

  if (state === "sent") {
    return (
      <div className="rounded-2xl bg-emerald-50 p-6 ring-1 ring-inset ring-emerald-200/70" role="status">
        <p className="font-semibold text-emerald-900">{t("contact.sentTitle")}</p>
        <p className="mt-1 text-sm text-emerald-900/80">{t("contact.sentBody", { email: form.email })}</p>
      </div>
    );
  }
  return (
    <form onSubmit={submit} className={`grid gap-4 ${compact ? "" : "sm:grid-cols-2"}`}>
      <Field label={t("contact.name")}>
        <input className="input" required minLength={2} maxLength={200} autoComplete="name" value={form.name} onChange={set("name")} />
      </Field>
      <Field label={t("contact.email")}>
        <input className="input" required type="email" autoComplete="email" value={form.email} onChange={set("email")} />
      </Field>
      <Field label={t("contact.phone")}>
        <input className="input" type="tel" autoComplete="tel" maxLength={50} value={form.phone} onChange={set("phone")} />
      </Field>
      <Field label={t("contact.company")}>
        <input className="input" autoComplete="organization" maxLength={200} value={form.company} onChange={set("company")} />
      </Field>
      <Field label={t("contact.topic")} className={compact ? "" : "sm:col-span-2"}>
        <select className="input" value={form.topic} onChange={set("topic")}>
          {TOPICS.map((v) => (
            <option key={v} value={v}>
              {t(`contact.topics.${v}`)}
            </option>
          ))}
        </select>
      </Field>
      <Field label={t("contact.message")} className={compact ? "" : "sm:col-span-2"}>
        <textarea className="input min-h-[8rem]" required minLength={5} maxLength={5000} value={form.message} onChange={set("message")} />
      </Field>
      {/* Hidden from people; spam bots fill it in. */}
      <input type="text" name="website" tabIndex={-1} autoComplete="off" value={form.website} onChange={set("website")} className="hidden" aria-hidden="true" />
      <div className={`flex flex-wrap items-center justify-between gap-3 ${compact ? "" : "sm:col-span-2"}`}>
        <FormError>{error}</FormError>
        <button type="submit" className="btn btn-primary ml-auto" disabled={state === "sending"}>
          {state === "sending" ? t("common.sending") : t("contact.send")}
        </button>
      </div>
    </form>
  );
}

/** The one public way to reach YGT besides the form: email and WhatsApp. */
export function ContactLinks({ className = "" }) {
  const { t } = useTranslation();
  const link = "inline-block py-2 -my-2 font-medium text-indigo-600 hover:text-indigo-700";
  return (
    <p className={`text-sm text-zinc-500 ${className}`}>
      {t("contact.orEmail")}{" "}
      <a href={`mailto:${LEGAL.email}`} className={link}>
        {LEGAL.email}
      </a>
      {" · "}
      {t("contact.orWhatsApp")}{" "}
      <a href={`https://wa.me/${LEGAL.whatsapp}`} target="_blank" rel="noopener noreferrer" className={`${link} tabular-nums`}>
        {LEGAL.phone}
      </a>
    </p>
  );
}

export function ContactPage() {
  const { t } = useTranslation();
  return (
    <PublicShell narrow>
      <section className="py-8">
        <h1 className="text-3xl font-semibold tracking-tight text-zinc-900">{t("contact.title")}</h1>
        <p className="mt-2 max-w-xl text-zinc-600">{t("contact.intro")}</p>
        <ContactLinks className="mt-2" />
        <div className="card mt-8 p-5 sm:p-7">
          <ContactForm />
        </div>
      </section>
    </PublicShell>
  );
}

// ---------------------------------------------------------------- passwords

export function ForgotPasswordPage() {
  const { t } = useTranslation();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await apiClient.post("/auth/forgot-password", { email });
      setSent(true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }
  return (
    <AuthShell>
      <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">{t("password.forgotTitle")}</h1>
      {sent ? (
        <p className="mt-3 text-sm text-zinc-600" role="status">
          {t("password.sent", { email })}
        </p>
      ) : (
        <>
          <p className="mt-1.5 text-sm text-zinc-500">{t("password.forgotIntro")}</p>
          <form onSubmit={submit} className="mt-7 space-y-5">
            <div>
              <label className="label" htmlFor="email">
                {t("login.email")}
              </label>
              <GlowField id="email" type="email" inputMode="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </div>
            <FormError>{error}</FormError>
            <button type="submit" className="btn btn-primary w-full" disabled={busy}>
              {busy ? t("common.sending") : t("password.sendLink")}
            </button>
          </form>
        </>
      )}
      <SwitchLink prompt={t("password.remembered")} to="/login" label={t("login.signIn")} />
    </AuthShell>
  );
}

/** The link in "Confirm your email". Works signed in or not. */
export function VerifyEmailPage() {
  const { t } = useTranslation();
  const { user, reloadUser } = useAuth();
  const [params] = useSearchParams();
  const [state, setState] = useState("checking"); // checking | done | failed
  const [error, setError] = useState("");
  const sent = useRef(false);
  useEffect(() => {
    if (sent.current) return; // once, even in React's double-run dev mode
    sent.current = true;
    apiClient
      .post("/auth/verify-email", { token: params.get("token") || "" })
      .then(() => {
        setState("done");
        reloadUser();
        announceVerified(); // other open tabs drop their reminder at once
      })
      .catch((err) => {
        const status = err?.response?.status;
        setError(status >= 400 && status < 500 ? t("verify.badLink") : errorMessage(err));
        setState("failed");
      });
  }, [params, reloadUser]);
  return (
    <AuthShell>
      <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">
        {t(state === "done" ? "verify.doneTitle" : state === "failed" ? "verify.failedTitle" : "verify.checking")}
      </h1>
      {state === "done" && <p className="mt-1.5 text-sm text-zinc-500">{t("verify.doneBody")}</p>}
      {state === "failed" && <FormError>{error}</FormError>}
      {state !== "checking" && (
        <Link to={user ? "/" : "/login"} className="btn btn-primary mt-7 w-full">
          {t(user ? "verify.goToApp" : "login.signIn")}
        </Link>
      )}
    </AuthShell>
  );
}

export function ResetPasswordPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(e) {
    e.preventDefault();
    if (password !== confirm) {
      setError(t("password.mismatch"));
      return;
    }
    setBusy(true);
    setError("");
    try {
      await apiClient.post("/auth/reset-password", { token, password });
      navigate("/login", { replace: true, state: { notice: t("password.done") } });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }
  return (
    <AuthShell>
      <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">{t("password.resetTitle")}</h1>
      <p className="mt-1.5 text-sm text-zinc-500">{t("password.resetIntro")}</p>
      <form onSubmit={submit} className="mt-7 space-y-5">
        <div>
          <label className="label" htmlFor="password">
            {t("password.new")}
          </label>
          <GlowField id="password" type="password" autoComplete="new-password" minLength={8} required value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="confirm">
            {t("password.confirm")}
          </label>
          <GlowField id="confirm" type="password" autoComplete="new-password" minLength={8} required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </div>
        <FormError>{error}</FormError>
        <button type="submit" className="btn btn-primary w-full" disabled={busy || !token}>
          {busy ? t("common.saving") : t("password.save")}
        </button>
      </form>
      <SwitchLink prompt={t("password.remembered")} to="/login" label={t("login.signIn")} />
    </AuthShell>
  );
}

/** From the invitation email: "Join <company> on YGT". They choose a
 *  password (typed twice), and they're in. */
export function InvitePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { acceptInvite, logout, user } = useAuth();
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const [invite, setInvite] = useState(null);
  const [linkError, setLinkError] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    apiClient
      .get("/auth/invite", { params: { token } })
      .then(({ data }) => setInvite(data))
      .catch((err) => setLinkError(errorMessage(err)));
  }, [token]);
  const mismatch = confirm.length > 0 && password !== confirm;
  async function submit(e) {
    e.preventDefault();
    if (password !== confirm) {
      setError(t("password.mismatch"));
      return;
    }
    setBusy(true);
    setError("");
    try {
      // Someone else signed in on this browser: this is the invited person now.
      if (user) await logout();
      await acceptInvite(token, password);
      queueWelcome();
      navigate("/", { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }
  if (linkError) {
    return (
      <AuthShell>
        <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">{t("invite.badLinkTitle")}</h1>
        <FormError>{linkError}</FormError>
        <SwitchLink prompt={t("invite.alreadyJoined")} to="/login" label={t("login.signIn")} />
      </AuthShell>
    );
  }
  return (
    <AuthShell>
      <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">
        {invite ? t("invite.title", { company: invite.company_name }) : t("common.loading")}
      </h1>
      {invite && <p className="mt-1.5 text-sm text-zinc-500">{t("invite.intro", { name: invite.full_name.split(" ")[0], email: invite.email })}</p>}
      <form onSubmit={submit} className="mt-7 space-y-5">
        <div>
          <label className="label" htmlFor="password">
            {t("invite.password")}
          </label>
          <GlowField id="password" type="password" autoComplete="new-password" minLength={8} required autoFocus value={password} onChange={(e) => setPassword(e.target.value)} />
          <span className="mt-1.5 block text-xs text-zinc-500">{t("register.passwordHint")}</span>
        </div>
        <div>
          <label className="label" htmlFor="confirm">
            {t("password.confirm")}
          </label>
          <GlowField id="confirm" type="password" autoComplete="new-password" minLength={8} required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          {mismatch && <span className="mt-1.5 block text-xs font-medium text-red-600">{t("password.mismatch")}</span>}
        </div>
        <FormError>{error}</FormError>
        {/* Joining records their agreement (backend invite_service). */}
        <p className="text-xs leading-relaxed text-zinc-500">
          <TermsLinks text={t("invite.agree", { terms: "{{terms}}", privacy: "{{privacy}}", interpolation: { escapeValue: false } })} />
        </p>
        <button type="submit" className="btn btn-primary w-full" disabled={busy || !invite || mismatch}>
          {busy ? t("common.saving") : t("invite.submit")}
        </button>
      </form>
    </AuthShell>
  );
}

// ---------------------------------------------------------------- legal

function Section({ title, children }) {
  return (
    <section className="mt-8">
      <h2 className="text-lg font-semibold text-zinc-900">{title}</h2>
      <div className="mt-2 space-y-3 text-[15px] leading-relaxed text-zinc-700">{children}</div>
    </section>
  );
}

const LEGAL_PAGES = {
  deleteAccount: {
    titleKey: "legal.deleteAccount",
    body: () => (
      <>
        <p>You can delete your YGT account yourself, at any time, from the app or the website:</p>
        <ol className="mt-3 list-decimal space-y-1 pl-5">
          <li>Sign in to YGT.</li>
          <li>Open <strong>My profile</strong> (your name, top right) or, for admins, <strong>Settings</strong>.</li>
          <li>Choose <strong>Delete my account</strong>, enter your password and confirm.</li>
        </ol>
        <Section title="What is deleted">
          <p>
            If you are the only admin of your company, the company and everything in it is deleted permanently: customers, deals, quotes, invoices,
            files and every team member's account. Any card subscription is cancelled first. If others still run the company, only your own account is
            removed: your name, email address and password are erased and you can no longer sign in.
          </p>
          <p className="mt-2">Payment records may be kept for as long as the law requires (for example for tax), and nothing else.</p>
        </Section>
        <Section title="Can't sign in?">
          <p>
            Email {LEGAL.email ? <a href={`mailto:${LEGAL.email}?subject=Delete%20my%20YGT%20account`} className="font-medium text-indigo-600">{LEGAL.email}</a> : "us"} from the
            address you signed up with and ask us to delete your account. We'll confirm it's you and delete it within 7 days.
          </p>
        </Section>
      </>
    ),
  },
  terms: {
    titleKey: "legal.termsFull",
    body: () => (
      <>
        <p>
          These terms apply when you or your organisation (“you”) use YGT (You Got This), a customer relationship management and invoicing service
          developed and run from South Africa by {LEGAL.company} (“YGT”, “we”). You accept them by ticking the box when you create an account (or by joining a
          team you were invited to), on behalf of your organisation. You can save or print this page at any time; the version you accepted is recorded with
          your account.
        </p>
        <Section title="1. Your account">
          <p>
            You must be 18 or older and allowed to act for your organisation. You are responsible for the people you invite, for keeping passwords safe, and for
            the information you put into YGT. Each person must use their own sign-in.
          </p>
        </Section>
        <Section title="2. Free trial, plans and payment">
          <p>
            Each organisation gets one 14-day free trial; no card is needed. A second trial for the same organisation, for example under a new email address, isn't
            allowed. After the trial you choose a plan (Hustle, Grow or Scale). If a trial ends or a plan is cancelled and you return later, you pay the plan's normal
            price from the start.
          </p>
          <p>
            Prices are shown in South African rand on the pricing page before you pay, and the price shown is the full price. {LEGAL.vat} Plans are paid in advance,
            monthly or yearly, by card through Paystack or by bank transfer. The service is available as soon as your account is created, and every invoice is
            kept in Settings &gt; Billing for you to view, download and print.
          </p>
          <p>
            If a payment fails and isn't fixed within a few days, or a trial ends unpaid, your account becomes read-only: you can still view and export your
            information, but you can't add, change or send anything until a plan is active again. We may change prices with at least 30 days' notice.
          </p>
        </Section>
        <Section title="3. Renewal and cancelling">
          <p>
            Monthly plans renew each month and yearly plans each year, until cancelled. For a yearly plan we email you between 40 and 80 business days before it
            renews, with the date, the price and how to cancel.
          </p>
          <p>
            You can cancel at any time in Settings &gt; Billing. Cancelling stops the next renewal; your plan keeps working until the end of the period you've paid
            for, then your workspace becomes read-only. Nothing is deleted, and you can still sign in, see and export your information. Your right to cancel within
            7 days, and refunds, are set out in our <Link to="/refunds" className="font-medium text-indigo-600">Refund policy</Link>.
          </p>
        </Section>
        <Section title="4. Your information">
          <p>
            Everything you add (clients, invoices, messages and so on) belongs to you. You can export it at any time. Under the Protection of Personal Information Act
            (POPIA) you are the responsible party for your clients' personal information and YGT is your operator: we process it only to provide the service, keep it
            secure, keep each organisation's information separate, and don't sell it. See our <Link to="/privacy" className="font-medium text-indigo-600">Privacy policy</Link>.
          </p>
        </Section>
        <Section title="5. Acceptable use">
          <p>
            Don't use YGT to send spam or unlawful messages, to break the law (including POPIA and the Consumer Protection Act), or to interfere with the service.
            Marketing must go only to people who agreed to receive it or, for your existing customers, who haven't opted out; every campaign includes an unsubscribe
            link. We may suspend accounts that break these terms.
          </p>
        </Section>
        <Section title="6. Your invoices and tax">
          <p>
            YGT helps you prepare quotes, invoices and statements, but you are responsible for their content and for your tax obligations, including whether you are
            registered for VAT. YGT doesn't give tax, legal or accounting advice.
          </p>
        </Section>
        <Section title="7. Availability and liability">
          <p>
            We work to keep YGT available and your information backed up, and we use encrypted connections and Paystack's secure payment pages. To the extent the
            law allows, our total liability for any claim is limited to the fees you paid in the three months before it arose, and we aren't liable for indirect or
            consequential loss. Nothing in these terms limits rights you have under the Consumer Protection Act or the Electronic Communications and Transactions Act
            that can't lawfully be limited.
          </p>
        </Section>
        <Section title="8. Complaints and disputes">
          <p>
            Tell us first, by a ticket in the app under Support or by email to {missing(LEGAL.email)}. We reply within 5 business days and aim to resolve it within
            20. If we can't, you may refer it to the Consumer Goods and Services Ombud (cgso.org.za) or the National Consumer Commission, or, about personal
            information, the Information Regulator. We don't belong to an industry self-regulatory body or subscribe to an industry code of conduct.
          </p>
        </Section>
        <Section title="9. Changes and law">
          <p>
            We'll tell you about material changes to these terms by email or in the app at least 30 days before they apply, and ask you to accept them. These terms
            are governed by the laws of the Republic of South Africa.
          </p>
        </Section>
        <Section title="10. About us">
          <CompanyDetails />
        </Section>
      </>
    ),
  },
  privacy: {
    titleKey: "legal.privacyFull",
    body: () => (
      <>
        <p>This policy explains how {LEGAL.company} handles personal information, in line with the Protection of Personal Information Act, 2013 (POPIA).</p>
        <Section title="1. Two roles">
          <p>
            <strong>Your account:</strong> for the details of the people who use YGT (names, email addresses, sign-in activity, billing details), we are the responsible
            party.
          </p>
          <p>
            <strong>Your clients' information:</strong> for the information organisations add about their own clients, the organisation is the responsible party and we
            are its operator. We process it only on their instructions, to provide the service.
          </p>
        </Section>
        <Section title="2. What we collect and why">
          <p>
            Account details, to run your account and support you; usage and security logs (such as sign-ins, errors and IP addresses), to keep the service secure and
            working; billing records, to charge for plans (card details are handled by Paystack, never stored by us); messages you send our support team or through
            our contact form; and a record of when you accepted our terms and what you chose about marketing, as proof of both.
          </p>
          <p>
            The free business check-up works in your browser: your answers aren't sent to us unless you ask for a walkthrough, and then we receive your answers
            with your name and contact details, to reply to you.
          </p>
        </Section>
        <Section title="3. Marketing">
          <p>
            We send you YGT's tips, product news and offers only if you agreed: by ticking the box when you signed up, by answering yes in the app, or in your
            profile. You can change your mind at any time in your profile, or by the unsubscribe link in every marketing email. Emails about your account, billing
            and security aren't marketing and still come.
          </p>
        </Section>
        <Section title="4. Cookies, browser storage and visit counts">
          <p>
            We don't use advertising or tracking cookies, or analytics that follow you. Your browser stores only what YGT needs to work: that you're signed in,
            your language, and where you were (for example, check-up answers in progress).
          </p>
          <p>
            To know how many people visit our public pages, we count visits without cookies: we record the page, the website or link that brought you (for
            example a search engine or one of our QR codes), and whether you're on a phone or a computer. To tell visitors apart within a day, we keep a code
            made from your internet address and browser that changes every day; we don't keep the address itself, and the code can't be used to follow you from
            one day to the next or to identify you. We keep visit counts for about 13 months.
          </p>
        </Section>
        <Section title="5. Sharing">
          <p>
            We share information only with service providers that help us run YGT (hosting, email delivery, payments through Paystack, and WhatsApp or SMS providers you
            connect yourself), under agreements that protect it, or when the law requires it. Some providers store information outside South Africa; we only use
            providers with adequate protection, as POPIA requires. We never sell personal information.
          </p>
        </Section>
        <Section title="6. Security and retention">
          <p>
            Information is encrypted in transit, passwords and connection secrets are stored encrypted, and each organisation's information is kept separate. We keep
            account information while your account is open and for as long as the law requires afterwards (for example, tax records); organisations can export or
            ask us to delete their information. If we learn of a security compromise affecting your information, we'll tell you and the Information Regulator, as
            POPIA requires.
          </p>
        </Section>
        <Section title="7. Your rights">
          <p>
            You may ask what personal information we hold about you, ask us to correct or delete it, object to processing, withdraw consent you gave, and complain to
            the Information Regulator (inforegulator.org.za). Requests for records under the Promotion of Access to Information Act (PAIA) go to our Information
            Officer. Clients of organisations using YGT should contact that organisation first.
          </p>
        </Section>
        <Section title="8. Information officer">
          <p>
            {LEGAL.informationOfficer}, {missing(LEGAL.email)}, {missing(LEGAL.phone)}. {LEGAL.company}, {missing(LEGAL.address)}.
          </p>
        </Section>
      </>
    ),
  },
  refunds: {
    titleKey: "legal.refunds",
    body: () => (
      <>
        <Section title="Cancelling your subscription">
          <p>
            You can cancel at any time in Settings &gt; Billing. When you cancel, your subscription runs until the end of the billing period you've paid for and then
            isn't renewed. You keep full use of YGT until that date; after it, your workspace becomes read-only and nothing is deleted.
          </p>
        </Section>
        <Section title="Free trial">
          <p>
            Every new organisation gets one 14-day free trial. We don't ask for a card, so nothing is charged during the trial. There's no second trial: if you return
            after a trial or a cancelled plan, you pay the plan's normal price.
          </p>
        </Section>
        <Section title="Changed your mind: 7 days">
          <p>
            You may cancel within 7 days of your first payment for a plan, without giving a reason, and we refund that payment in full. This includes the cooling-off
            right in section 44 of the Electronic Communications and Transactions Act.
          </p>
        </Section>
        <Section title="Monthly plans">
          <p>After those 7 days you can cancel at any time; your plan runs to the end of the month you've paid for and isn't renewed. We don't refund part-months.</p>
        </Section>
        <Section title="Yearly plans">
          <p>
            If you cancel within 14 days of a yearly payment, we refund it in full. After that, the plan normally runs to the end of the year and isn't renewed. We
            email you 40 to 80 business days before a yearly plan renews.
          </p>
          <p>
            If the Consumer Protection Act applies to you (individuals, and businesses with an annual turnover or assets below R2 million), you may end a yearly plan
            early on 20 business days' notice. We then refund the whole months left after the notice period, less a reasonable cancellation charge of no more than
            one month's fee.
          </p>
        </Section>
        <Section title="Mistakes and outages">
          <p>If you were charged in error, or a serious outage on our side stopped you working, we'll refund the affected amount.</p>
        </Section>
        <Section title="How to ask">
          <p>
            Log a ticket in the app under Support, or email {missing(LEGAL.email)}. Approved refunds go back to the card you paid with through Paystack, or to your bank
            account if you paid by transfer, usually within 5 to 10 business days.
          </p>
        </Section>
      </>
    ),
  },
};

/** Who YGT is, as the Electronic Communications and Transactions Act (s43) asks. */
function CompanyDetails() {
  const rows = [
    ["Name", LEGAL.company],
    ["Legal status", LEGAL.status],
    ["Registration number", missing(LEGAL.registration)],
    ["Directors", LEGAL.directors],
    ["Physical address (also for legal notices)", missing(LEGAL.address)],
    ["Phone", missing(LEGAL.phone)],
    ["Email", missing(LEGAL.email)],
    ["Website", "yougt.co.za"],
  ];
  return (
    <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[max-content_1fr]">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="font-medium text-zinc-900">{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function LegalPage({ kind }) {
  const { t } = useTranslation();
  const page = LEGAL_PAGES[kind];
  return (
    <PublicShell narrow>
      <article className="py-6">
        <h1 className="text-3xl font-semibold tracking-tight text-zinc-900">{t(page.titleKey)}</h1>
        <p className="mt-2 text-sm text-zinc-500">
          {t("legal.updated", { date: LEGAL.updated })} · {t("legal.englishOnly")}
        </p>
        <div className="mt-4 text-[15px] leading-relaxed text-zinc-700">{page.body()}</div>
      </article>
    </PublicShell>
  );
}
