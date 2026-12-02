import { createContext, useContext, useEffect, useRef, useState } from "react";
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";
import { BrandMark } from "../components/Brand";
import { errorMessage, formatDate, formatDateTime, formatMoney } from "../utils/format";

/* The subcontractors' own site (yougt.co.za/sub): they sign in with a code
   emailed to them and see their jobs from every company they work for.
   Its own sign-in, separate from the YGT app's: it talks to the API
   directly (not apiClient, which would send a staff member's token). */

const BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api/v1";
const KEY = "ygt-sub-session";
const WHEN = { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" };
const MAX_PHOTOS = 6;
const MAX_EDGE = 1600;

const store = {
  get: () => {
    try {
      return localStorage.getItem(KEY);
    } catch {
      return null;
    }
  },
  set: (token) => {
    try {
      if (token) localStorage.setItem(KEY, token);
      else localStorage.removeItem(KEY);
    } catch {
      // Private mode: they sign in again next time.
    }
  },
};

const api = axios.create({ baseURL: BASE });
api.interceptors.request.use((config) => {
  const token = store.get();
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

/** A phone photo shrunk to about 200–400 KB before it's sent. */
async function shrink(file) {
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, MAX_EDGE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close?.();
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.78));
    if (blob) return new File([blob], "photo.jpg", { type: "image/jpeg" });
  } catch {
    // Send it as it is if the browser can't read it.
  }
  return file;
}

/** A private page: never indexed, never passes its address on. */
function usePrivatePage(title) {
  useEffect(() => {
    const metas = [
      ["robots", "noindex, nofollow"],
      ["referrer", "no-referrer"],
    ].map(([name, content]) => {
      const meta = document.createElement("meta");
      meta.name = name;
      meta.content = content;
      document.head.appendChild(meta);
      return meta;
    });
    return () => metas.forEach((m) => m.remove());
  }, []);
  useEffect(() => {
    if (title) document.title = title;
  }, [title]);
}

const phoneDigits = (phone) => {
  const digits = (phone || "").replace(/\D/g, "");
  return digits.startsWith("0") ? `27${digits.slice(1)}` : digits;
};

// ---------------------------------------------------------------- icons

const Icon = {
  jobs: (
    <path d="M9 6V4.8C9 4.36 9.36 4 9.8 4h4.4c.44 0 .8.36.8.8V6m-11 3.5V18c0 .55.45 1 1 1h14c.55 0 1-.45 1-1V9.5M4 9.5c0-.83.67-1.5 1.5-1.5h13c.83 0 1.5.67 1.5 1.5 0 2-3.58 3.5-8 3.5S4 11.5 4 9.5Zm8 3.5v1.5" />
  ),
  history: <path d="M12 7v5l3 2m6-2a9 9 0 1 1-2.64-6.36M21 4v4h-4" />,
  account: <path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 8c0-3.31 3.13-6 7-6s7 2.69 7 6" />,
  back: <path d="m15 18-6-6 6-6" />,
  chevron: <path d="m9 18 6-6-6-6" />,
  pin: <path d="M12 21s-6-5.33-6-10a6 6 0 1 1 12 0c0 4.67-6 10-6 10Zm0-8a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z" />,
  calendar: <path d="M7 3v3m10-3v3M4 9h16M5 5h14c.55 0 1 .45 1 1v13c0 .55-.45 1-1 1H5c-.55 0-1-.45-1-1V6c0-.55.45-1 1-1Z" />,
  phone: <path d="M5 4h3l2 5-2.5 1.5a11 11 0 0 0 6 6L15 14l5 2v3a1 1 0 0 1-1 1A16 16 0 0 1 4 5a1 1 0 0 1 1-1Z" />,
  mail: <path d="M4 6h16v12H4zM4 7l8 6 8-6" />,
  camera: <path d="M4 8h3l2-3h6l2 3h3v11H4zM12 16.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z" />,
  check: <path d="m5 12.5 4.5 4.5L19 7.5" />,
};

function Svg({ name, className = "h-5 w-5" }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {Icon[name]}
    </svg>
  );
}

const TONE = {
  offered: "bg-sky-50 text-sky-700 ring-sky-200/80",
  accepted: "bg-indigo-50 text-indigo-700 ring-indigo-200/80",
  completed: "bg-amber-50 text-amber-800 ring-amber-200/80",
  confirmed: "bg-emerald-50 text-emerald-700 ring-emerald-200/80",
  declined: "bg-zinc-100 text-zinc-600 ring-zinc-200",
  withdrawn: "bg-zinc-100 text-zinc-500 ring-zinc-200",
};

function Status({ status }) {
  const { t } = useTranslation();
  return <span className={`inline-flex shrink-0 items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${TONE[status]}`}>{t(`subs.portal.status.${status}`)}</span>;
}

function Progress({ value, label }) {
  return (
    <div className="flex items-center gap-2.5">
      <div className="h-2 flex-1 overflow-hidden rounded-full bg-zinc-100" role="progressbar" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
        <div className="h-full rounded-full bg-gradient-to-r from-brand-blue to-brand-violet transition-[width] duration-500 ease-out" style={{ width: `${value}%` }} />
      </div>
      <span className="w-10 text-right text-sm font-semibold tabular-nums text-zinc-700">{value}%</span>
    </div>
  );
}

// ---------------------------------------------------------------- data

const Data = createContext(null);
const useSub = () => useContext(Data);

function useOverview() {
  return useQuery({
    queryKey: ["sub-me"],
    queryFn: () => api.get("/public/sub/me").then((r) => r.data),
    enabled: Boolean(store.get()),
    retry: (count, error) => error?.response?.status !== 401 && count < 2,
    refetchOnWindowFocus: true,
  });
}

/** The signed-in frame: header, tabs (bottom bar on phones), and the data. */
export function SubLayout() {
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { data, error, isLoading } = useOverview();
  const [busy, setBusy] = useState(null);
  usePrivatePage(t("subs.site.title"));

  const signedOut = !store.get() || error?.response?.status === 401;
  useEffect(() => {
    if (signedOut) {
      store.set(null);
      queryClient.removeQueries({ queryKey: ["sub-me"] });
    }
  }, [signedOut, queryClient]);
  if (signedOut) return <Navigate to="/sub/sign-in" replace state={{ from: location.pathname }} />;

  // Every action answers with the whole picture again.
  const act = async (key, path, body) => {
    setBusy(key);
    try {
      const res = await api.post(`/public/sub/${path}`, body);
      queryClient.setQueryData(["sub-me"], res.data);
      return true;
    } catch (e) {
      if (e?.response?.status === 401) {
        store.set(null);
        navigate("/sub/sign-in", { replace: true });
      } else toast.error(errorMessage(e));
      return false;
    } finally {
      setBusy(null);
    }
  };

  const offers = data?.jobs.filter((j) => j.status === "offered").length ?? 0;
  const companies = new Map((data?.companies ?? []).map((c) => [c.id, c]));
  const tabs = [
    { to: "/sub/jobs", label: t("subs.site.tabs.jobs"), icon: "jobs", badge: offers },
    { to: "/sub/history", label: t("subs.site.tabs.history"), icon: "history" },
    { to: "/sub/account", label: t("subs.site.tabs.account"), icon: "account" },
  ];

  return (
    <Data.Provider value={{ data, companies, act, busy }}>
      <div className="min-h-dvh bg-canvas">
        <header className="sticky top-0 z-20 border-b border-zinc-200/80 bg-white/90 backdrop-blur">
          <div className="mx-auto flex h-14 max-w-3xl items-center gap-3 px-4">
            <Link to="/sub/jobs" className="flex min-w-0 items-center gap-2.5">
              <BrandMark size="sm" />
              <span className="min-w-0 leading-tight">
                <span className="block text-sm font-semibold text-midnight">YGT</span>
                <span className="block truncate text-[11px] text-zinc-500">{t("subs.site.tagline")}</span>
              </span>
            </Link>
            <nav className="ml-auto hidden items-center gap-1 md:flex" aria-label={t("subs.site.nav")}>
              {tabs.map((tab) => (
                <NavLink
                  key={tab.to}
                  to={tab.to}
                  className={({ isActive }) =>
                    `relative flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${isActive ? "bg-indigo-50 text-indigo-700" : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900"}`
                  }
                >
                  <Svg name={tab.icon} className="h-[18px] w-[18px]" />
                  {tab.label}
                  {tab.badge > 0 && <span className="rounded-full bg-brand-blue px-1.5 text-[11px] font-semibold text-white">{tab.badge}</span>}
                </NavLink>
              ))}
            </nav>
            {data && (
              <Link to="/sub/account" className="ml-auto flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-midnight text-sm font-semibold text-white md:ml-2" aria-label={t("subs.site.tabs.account")}>
                {(data.name || "?").trim().charAt(0).toUpperCase()}
              </Link>
            )}
          </div>
        </header>

        <main className="mx-auto max-w-3xl px-4 pb-28 pt-5 md:pb-12">
          {isLoading || !data ? (
            <div className="space-y-3" aria-busy="true">
              <div className="h-8 w-40 animate-pulse rounded-lg bg-zinc-200/70" />
              <div className="h-28 animate-pulse rounded-2xl bg-white" />
              <div className="h-28 animate-pulse rounded-2xl bg-white" />
            </div>
          ) : (
            <Outlet />
          )}
        </main>

        <nav
          className="fixed inset-x-0 bottom-0 z-20 border-t border-zinc-200 bg-white/95 backdrop-blur md:hidden"
          style={{ paddingBottom: "env(safe-area-inset-bottom)" }}
          aria-label={t("subs.site.nav")}
        >
          <div className="mx-auto grid max-w-md grid-cols-3">
            {tabs.map((tab) => (
              <NavLink
                key={tab.to}
                to={tab.to}
                className={({ isActive }) => `relative flex h-16 flex-col items-center justify-center gap-1 text-[11px] font-medium ${isActive ? "text-indigo-700" : "text-zinc-500"}`}
              >
                {({ isActive }) => (
                  <>
                    {isActive && <span className="absolute inset-x-8 top-0 h-0.5 rounded-full bg-indigo-600" />}
                    <span className="relative">
                      <Svg name={tab.icon} className="h-6 w-6" />
                      {tab.badge > 0 && (
                        <span className="absolute -right-2.5 -top-1.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-brand-blue px-1 text-[10px] font-semibold text-white ring-2 ring-white">
                          {tab.badge}
                        </span>
                      )}
                    </span>
                    {tab.label}
                  </>
                )}
              </NavLink>
            ))}
          </div>
        </nav>
      </div>
    </Data.Provider>
  );
}

// ---------------------------------------------------------------- jobs

function CompanyFilter({ value, onChange }) {
  const { t } = useTranslation();
  const { data } = useSub();
  if (data.companies.length < 2) return null;
  const options = [{ id: "", name: t("subs.site.allCompanies") }, ...data.companies];
  return (
    <div className="-mx-4 mb-4 flex gap-2 overflow-x-auto px-4 pb-1" role="group" aria-label={t("subs.site.filterCompanies")}>
      {options.map((c) => (
        <button
          key={c.id || "all"}
          type="button"
          aria-pressed={value === c.id}
          onClick={() => onChange(c.id)}
          className={`shrink-0 rounded-full px-3.5 py-1.5 text-sm font-medium ring-1 ring-inset transition-colors ${value === c.id ? "bg-midnight text-white ring-midnight" : "bg-white text-zinc-700 ring-zinc-200 hover:bg-zinc-50"}`}
        >
          {c.name}
        </button>
      ))}
    </div>
  );
}

function SectionTitle({ children, count }) {
  return (
    <h2 className="mb-2.5 flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-zinc-500">
      {children}
      {count > 0 && <span className="rounded-full bg-zinc-200/80 px-1.5 py-px text-[11px] text-zinc-700">{count}</span>}
    </h2>
  );
}

function Empty({ title, body }) {
  return (
    <div className="rounded-2xl border border-dashed border-zinc-300 bg-white/60 px-5 py-8 text-center">
      <span className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-full bg-indigo-50 text-indigo-600">
        <Svg name="jobs" />
      </span>
      <p className="font-medium text-zinc-900">{title}</p>
      {body && <p className="mx-auto mt-1 max-w-sm text-sm text-zinc-500">{body}</p>}
    </div>
  );
}

function dates(job) {
  return job.end_date && job.end_date !== job.start_date ? `${formatDate(job.start_date)} – ${formatDate(job.end_date)}` : formatDate(job.start_date);
}

/** One job in a list: tap for everything about it. */
function JobCard({ job, highlight = false }) {
  const { t } = useTranslation();
  const { companies } = useSub();
  const company = companies.get(job.company_id);
  const open = job.tasks.filter((x) => !x.done_at);
  const late = open.filter((x) => x.overdue).length;
  const next = open[0];
  return (
    <Link
      to={`/sub/jobs/${job.id}`}
      className={`group block rounded-2xl bg-white p-4 shadow-card ring-1 transition hover:shadow-pop active:scale-[0.995] ${highlight ? "ring-sky-200" : "ring-zinc-200/70"}`}
    >
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="truncate text-xs font-medium text-zinc-500">{company?.name}</p>
          <h3 className="mt-0.5 font-semibold leading-snug text-zinc-900">{job.title}</h3>
        </div>
        <Status status={job.status} />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-zinc-600">
        <span className="inline-flex items-center gap-1.5">
          <Svg name="calendar" className="h-4 w-4 text-zinc-400" />
          {dates(job)}
        </span>
        {job.amount != null && <span className="font-medium tabular-nums text-zinc-900">{formatMoney(job.amount)}</span>}
      </div>
      {job.status === "accepted" && (
        <div className="mt-3 space-y-1.5">
          <Progress value={job.progress} label={t("subs.progress")} />
          {job.tasks.length > 0 && (
            <p className="text-xs text-zinc-500">
              {t("subs.tasks.count", { done: job.tasks.length - open.length, total: job.tasks.length })}
              {late > 0 && <span className="font-medium text-red-700"> · {t("subs.tasks.overdueCount", { count: late })}</span>}
              {next && <span className="block truncate text-zinc-600">{t("subs.site.next", { task: next.title })}</span>}
            </p>
          )}
        </div>
      )}
      <span className="mt-3 flex items-center justify-end gap-1 text-sm font-medium text-indigo-700">
        {job.status === "offered" ? t("subs.site.seeOffer") : t("subs.site.open")}
        <Svg name="chevron" className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
      </span>
    </Link>
  );
}

export function SubJobs() {
  const { t } = useTranslation();
  const { data } = useSub();
  const [company, setCompany] = useState("");
  const mine = data.jobs.filter((j) => !company || j.company_id === company);
  const offers = mine.filter((j) => j.status === "offered");
  const current = mine.filter((j) => j.status === "accepted" || j.status === "completed").sort((a, b) => a.start_date.localeCompare(b.start_date));
  const first = (data.name || "").split(" ")[0];
  return (
    <div>
      <div className="mb-5">
        <h1 className="text-2xl font-semibold tracking-tight text-midnight">{t("subs.portal.hello", { name: first })}</h1>
        <p className="mt-1 text-sm text-zinc-600">
          {offers.length || current.length
            ? [
                offers.length ? t("subs.site.summaryOffers", { count: offers.length }) : null,
                current.length ? t("subs.site.summaryCurrent", { count: current.length }) : null,
              ]
                .filter(Boolean)
                .join(" · ")
            : t("subs.site.summaryNone")}
        </p>
      </div>
      <CompanyFilter value={company} onChange={setCompany} />

      {offers.length > 0 && (
        <section className="mb-7">
          <SectionTitle count={offers.length}>{t("subs.site.newOffers")}</SectionTitle>
          <div className="grid gap-3 md:grid-cols-2">
            {offers.map((job) => (
              <JobCard key={job.id} job={job} highlight />
            ))}
          </div>
        </section>
      )}

      <section>
        <SectionTitle count={current.length}>{t("subs.site.underWay")}</SectionTitle>
        {current.length ? (
          <div className="grid gap-3 md:grid-cols-2">
            {current.map((job) => (
              <JobCard key={job.id} job={job} />
            ))}
          </div>
        ) : (
          <Empty title={t(offers.length ? "subs.portal.noCurrentYet" : "subs.site.noJobs")} body={offers.length ? null : t("subs.site.noJobsBody")} />
        )}
      </section>
    </div>
  );
}

export function SubHistory() {
  const { t } = useTranslation();
  const { data, companies } = useSub();
  const [company, setCompany] = useState("");
  const past = data.jobs
    .filter((j) => ["confirmed", "declined", "withdrawn"].includes(j.status) && (!company || j.company_id === company))
    .sort((a, b) => b.start_date.localeCompare(a.start_date));
  return (
    <div>
      <h1 className="mb-1 text-2xl font-semibold tracking-tight text-midnight">{t("subs.site.tabs.history")}</h1>
      <p className="mb-5 text-sm text-zinc-600">{t("subs.site.historyIntro")}</p>
      <CompanyFilter value={company} onChange={setCompany} />
      {past.length ? (
        <ul className="divide-y divide-zinc-100 overflow-hidden rounded-2xl bg-white shadow-card ring-1 ring-zinc-200/70">
          {past.map((job) => (
            <li key={job.id}>
              <Link to={`/sub/jobs/${job.id}`} className="flex items-center gap-3 px-4 py-3.5 hover:bg-zinc-50">
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium text-zinc-900">{job.title}</span>
                  <span className="block truncate text-xs text-zinc-500">
                    {companies.get(job.company_id)?.name} · {dates(job)}
                    {job.amount != null && ` · ${formatMoney(job.amount)}`}
                  </span>
                </span>
                <Status status={job.status} />
                <Svg name="chevron" className="h-4 w-4 shrink-0 text-zinc-400" />
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <Empty title={t("subs.site.noHistory")} body={t("subs.site.noHistoryBody")} />
      )}
    </div>
  );
}

// ---------------------------------------------------------------- one job

/** A photo from site: fetched with their session (an <img> can't send it). */
function Photo({ jobId, id }) {
  const { t } = useTranslation();
  const [url, setUrl] = useState(null);
  useEffect(() => {
    let alive = true;
    let made = null;
    api
      .get(`/public/sub/jobs/${jobId}/photos/${id}`, { responseType: "blob" })
      .then((res) => {
        made = URL.createObjectURL(res.data);
        if (alive) setUrl(made);
      })
      .catch(() => {});
    return () => {
      alive = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [jobId, id]);
  return url ? (
    <a href={url} target="_blank" rel="noreferrer" className="shrink-0">
      <img src={url} alt={t("subs.photo")} className="h-16 w-16 rounded-lg object-cover ring-1 ring-zinc-200" />
    </a>
  ) : (
    <span className="h-16 w-16 shrink-0 animate-pulse rounded-lg bg-zinc-100" />
  );
}

function Card({ title, children, className = "" }) {
  return (
    <section className={`rounded-2xl bg-white p-4 shadow-card ring-1 ring-zinc-200/70 sm:p-5 ${className}`}>
      {title && <h2 className="mb-3 text-sm font-semibold text-zinc-900">{title}</h2>}
      {children}
    </section>
  );
}

function Fact({ icon, label, children }) {
  return (
    <div className="flex gap-3">
      <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-zinc-100 text-zinc-500">
        <Svg name={icon} className="h-4 w-4" />
      </span>
      <div className="min-w-0">
        <p className="text-xs text-zinc-500">{label}</p>
        <div className="text-sm text-zinc-900">{children}</div>
      </div>
    </div>
  );
}

function OfferActions({ job }) {
  const { t } = useTranslation();
  const { act, busy } = useSub();
  const [declining, setDeclining] = useState(false);
  const [reason, setReason] = useState("");
  if (declining) {
    return (
      <div className="space-y-3">
        <label className="block">
          <span className="label">{t("subs.portal.declineReason")}</span>
          <textarea className="input" rows={2} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} autoFocus />
        </label>
        <div className="grid grid-cols-2 gap-2">
          <button type="button" className="btn btn-secondary" onClick={() => setDeclining(false)}>
            {t("subs.portal.back")}
          </button>
          <button
            type="button"
            className="btn btn-danger"
            disabled={busy === "decline"}
            onClick={async () => (await act("decline", `jobs/${job.id}/decline`, { reason: reason.trim() || null })) && toast.success(t("subs.site.declined"))}
          >
            {t("subs.portal.decline")}
          </button>
        </div>
      </div>
    );
  }
  return (
    <div className="grid grid-cols-2 gap-2">
      <button type="button" className="btn btn-secondary" onClick={() => setDeclining(true)}>
        {t("subs.portal.decline")}
      </button>
      <button
        type="button"
        className="btn btn-primary"
        disabled={busy === "accept"}
        onClick={async () => (await act("accept", `jobs/${job.id}/accept`)) && toast.success(t("subs.site.accepted"))}
      >
        {busy === "accept" ? t("subs.portal.saving") : t("subs.portal.accept")}
      </button>
    </div>
  );
}

/** The job's tasks: tap one to tick it off, with a note or photo if useful. */
function Tasks({ job }) {
  const { t } = useTranslation();
  const { act, busy } = useSub();
  const [open, setOpen] = useState(null);
  const [note, setNote] = useState("");
  const [photo, setPhoto] = useState(null);
  const [preparing, setPreparing] = useState(false);
  const fileRef = useRef(null);
  useEffect(() => () => photo && URL.revokeObjectURL(photo.url), [photo]);
  const canTick = job.status === "accepted";
  const close = () => {
    setOpen(null);
    setNote("");
    setPhoto(null);
  };
  const pick = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setPreparing(true);
    const shrunk = await shrink(file);
    setPreparing(false);
    setPhoto({ file: shrunk, url: URL.createObjectURL(shrunk) });
  };
  const tick = async (task) => {
    const body = new FormData();
    if (note.trim()) body.append("note", note.trim());
    if (photo) body.append("photos", photo.file);
    if (await act(`task-${task.id}`, `tasks/${task.id}/done`, body)) {
      toast.success(t("subs.portal.taskDone"));
      close();
    }
  };
  const done = job.tasks.filter((task) => task.done_at).length;
  return (
    <Card
      title={
        <span className="flex items-baseline justify-between gap-2">
          {t("subs.tasks.title")}
          <span className="text-xs font-normal tabular-nums text-zinc-500">{t("subs.tasks.count", { done, total: job.tasks.length })}</span>
        </span>
      }
    >
      <ul className="-mx-2 space-y-1">
        {job.tasks.map((task) => (
          <li key={task.id} className={`rounded-xl ${open === task.id ? "bg-zinc-50 ring-1 ring-zinc-200" : ""}`}>
            <button
              type="button"
              disabled={Boolean(task.done_at) || !canTick}
              aria-expanded={open === task.id}
              onClick={() => (open === task.id ? close() : (close(), setOpen(task.id)))}
              className="flex min-h-12 w-full items-start gap-3 rounded-xl px-2 py-2.5 text-left enabled:hover:bg-zinc-50 enabled:active:bg-zinc-100"
            >
              <span
                className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full ring-2 ring-inset transition-colors ${task.done_at ? "bg-emerald-500 text-white ring-emerald-500" : task.overdue ? "ring-red-400" : "ring-zinc-300"}`}
                aria-hidden="true"
              >
                {task.done_at && <Svg name="check" className="h-3.5 w-3.5" />}
              </span>
              <span className="min-w-0 flex-1">
                <span className={`block break-words text-sm ${task.done_at ? "text-zinc-500 line-through decoration-zinc-300" : "font-medium text-zinc-900"}`}>{task.title}</span>
                <span className={`block text-xs ${task.overdue ? "font-medium text-red-700" : "text-zinc-500"}`}>
                  {task.done_at
                    ? t("subs.tasks.doneAt", { when: formatDateTime(task.done_at, WHEN) })
                    : task.due_date
                      ? t(task.overdue ? "subs.tasks.overdue" : "subs.tasks.due", { date: formatDate(task.due_date) })
                      : canTick
                        ? t("subs.portal.tapToTick")
                        : ""}
                </span>
              </span>
            </button>
            {open === task.id && (
              <div className="space-y-2.5 px-2 pb-3 pl-11">
                <textarea className="input" rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("subs.portal.taskNote")} aria-label={t("subs.portal.taskNote")} />
                <div className="flex items-center gap-2">
                  {photo ? (
                    <span className="relative">
                      <img src={photo.url} alt="" className="h-14 w-14 rounded-lg object-cover ring-1 ring-zinc-200" />
                      <button type="button" aria-label={t("subs.portal.removePhoto")} onClick={() => setPhoto(null)} className="absolute -right-2 -top-2 flex h-6 w-6 items-center justify-center rounded-full bg-black/60 text-xs text-white">
                        ×
                      </button>
                    </span>
                  ) : (
                    <button type="button" className="btn btn-secondary !h-9 gap-1.5 !text-xs" disabled={preparing} onClick={() => fileRef.current?.click()}>
                      <Svg name="camera" className="h-4 w-4" />
                      {preparing ? t("subs.portal.preparing") : t("subs.portal.addPhoto")}
                    </button>
                  )}
                  <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={pick} />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <button type="button" className="btn btn-secondary" onClick={close}>
                    {t("subs.portal.back")}
                  </button>
                  <button type="button" className="btn btn-primary" disabled={preparing || busy === `task-${task.id}`} onClick={() => tick(task)}>
                    {busy === `task-${task.id}` ? t("subs.portal.saving") : t("subs.portal.tickTask")}
                  </button>
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}

const QUICK = [25, 50, 75];

/** Under way: post progress, notes and photos, or say it's done. */
function WorkActions({ job }) {
  const { t } = useTranslation();
  const { act, busy } = useSub();
  const [mode, setMode] = useState(null); // progress | done
  const [progress, setProgress] = useState(null);
  const [note, setNote] = useState("");
  const [photos, setPhotos] = useState([]);
  const [preparing, setPreparing] = useState(false);
  const fileRef = useRef(null);
  const previews = useRef([]);
  useEffect(() => () => previews.current.forEach((url) => URL.revokeObjectURL(url)), []);
  const reset = () => {
    setMode(null);
    setProgress(null);
    setNote("");
    previews.current.forEach((url) => URL.revokeObjectURL(url));
    previews.current = [];
    setPhotos([]);
  };
  const pick = async (event) => {
    const files = [...(event.target.files ?? [])];
    event.target.value = "";
    if (!files.length) return;
    const room = MAX_PHOTOS - photos.length;
    if (files.length > room) toast.error(t("subs.portal.tooManyPhotos", { count: MAX_PHOTOS }));
    setPreparing(true);
    const shrunk = await Promise.all(files.slice(0, room).map(shrink));
    setPreparing(false);
    setPhotos((list) => [
      ...list,
      ...shrunk.map((file) => {
        const url = URL.createObjectURL(file);
        previews.current.push(url);
        return { file, url };
      }),
    ]);
  };
  const submitProgress = async () => {
    const body = new FormData();
    if (progress != null) body.append("progress", String(progress));
    if (note.trim()) body.append("note", note.trim());
    photos.forEach(({ file }) => body.append("photos", file));
    if (await act("progress", `jobs/${job.id}/updates`, body)) {
      toast.success(t("subs.portal.sent"));
      reset();
    }
  };
  const submitDone = async () => {
    if (await act("done", `jobs/${job.id}/done`, { reason: note.trim() || null })) {
      toast.success(t("subs.portal.doneSent"));
      reset();
    }
  };
  const openTasks = job.tasks.filter((task) => !task.done_at).length;
  const canSend = progress != null || note.trim() || photos.length > 0;

  if (job.status === "completed") {
    return <p className="rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">{t("subs.portal.waitingConfirm")}</p>;
  }
  if (mode === "progress") {
    return (
      <Card title={t("subs.portal.addProgress")}>
        <div className="space-y-4">
          {job.tasks.length > 0 ? (
            <p className="rounded-lg bg-zinc-50 px-3 py-2 text-xs text-zinc-600">{t("subs.portal.progressFromTasks")}</p>
          ) : (
            <div>
              <span className="label">{t("subs.portal.howFar")}</span>
              <div className="grid grid-cols-4 gap-2">
                {QUICK.map((value) => (
                  <button key={value} type="button" aria-pressed={progress === value} onClick={() => setProgress(progress === value ? null : value)} className={`btn !px-0 ${progress === value ? "btn-primary" : "btn-secondary"}`}>
                    {value}%
                  </button>
                ))}
                <input
                  className="input text-center"
                  type="number"
                  inputMode="numeric"
                  min="0"
                  max="100"
                  placeholder="%"
                  aria-label={t("subs.portal.otherPercent")}
                  value={progress != null && !QUICK.includes(progress) ? progress : ""}
                  onChange={(e) => setProgress(e.target.value === "" ? null : Math.max(0, Math.min(100, Number(e.target.value))))}
                />
              </div>
            </div>
          )}
          <label className="block">
            <span className="label">{t("subs.portal.note")}</span>
            <textarea className="input" rows={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("subs.portal.notePlaceholder")} />
          </label>
          <div>
            <span className="label">{t("subs.portal.photos")}</span>
            <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
              {photos.map((p, i) => (
                <div key={p.url} className="relative">
                  <img src={p.url} alt="" className="aspect-square w-full rounded-xl object-cover ring-1 ring-zinc-200" />
                  <button type="button" aria-label={t("subs.portal.removePhoto")} onClick={() => setPhotos((list) => list.filter((_, j) => j !== i))} className="absolute right-1 top-1 flex h-7 w-7 items-center justify-center rounded-full bg-black/60 text-white">
                    ×
                  </button>
                </div>
              ))}
              {photos.length < MAX_PHOTOS && (
                <button type="button" onClick={() => fileRef.current?.click()} disabled={preparing} className="flex aspect-square w-full flex-col items-center justify-center gap-1 rounded-xl border-2 border-dashed border-zinc-300 text-xs font-medium text-zinc-500 hover:border-indigo-300 hover:text-indigo-600">
                  <Svg name="camera" className="h-6 w-6" />
                  {preparing ? t("subs.portal.preparing") : t("subs.portal.addPhoto")}
                </button>
              )}
            </div>
            <input ref={fileRef} type="file" accept="image/*" multiple className="hidden" onChange={pick} />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <button type="button" className="btn btn-secondary" onClick={reset}>
              {t("subs.portal.back")}
            </button>
            <button type="button" className="btn btn-primary" disabled={!canSend || preparing || busy === "progress"} onClick={submitProgress}>
              {busy === "progress" ? t("subs.portal.sending") : t("subs.portal.send")}
            </button>
          </div>
        </div>
      </Card>
    );
  }
  if (mode === "done") {
    return (
      <Card title={t("subs.portal.markDone")}>
        <div className="space-y-3">
          <p className="text-sm text-zinc-600">{t("subs.portal.doneExplain")}</p>
          <label className="block">
            <span className="label">{t("subs.portal.doneNote")}</span>
            <textarea className="input" rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="grid grid-cols-2 gap-2">
            <button type="button" className="btn btn-secondary" onClick={reset}>
              {t("subs.portal.back")}
            </button>
            <button type="button" className="btn btn-primary" disabled={busy === "done"} onClick={submitDone}>
              {t("subs.portal.markDone")}
            </button>
          </div>
        </div>
      </Card>
    );
  }
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2">
        <button type="button" className="btn btn-secondary" disabled={openTasks > 0} onClick={() => setMode("done")}>
          {t("subs.portal.markDone")}
        </button>
        <button type="button" className="btn btn-primary gap-1.5" onClick={() => setMode("progress")}>
          <Svg name="camera" className="h-4 w-4" />
          {t("subs.portal.addProgress")}
        </button>
      </div>
      {openTasks > 0 && <p className="text-center text-xs text-zinc-500">{t("subs.portal.tasksLeft", { count: openTasks })}</p>}
    </div>
  );
}

export function SubJob() {
  const { t } = useTranslation();
  const { id } = useParams();
  const { data, companies } = useSub();
  const navigate = useNavigate();
  const job = data.jobs.find((j) => j.id === id);
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [id]);
  if (!job) {
    return (
      <Empty title={t("subs.site.notFound")} body={<Link to="/sub/jobs" className="font-medium text-indigo-700 underline">{t("subs.site.backToJobs")}</Link>} />
    );
  }
  const company = companies.get(job.company_id);
  const backTo = ["confirmed", "declined", "withdrawn"].includes(job.status) ? "/sub/history" : "/sub/jobs";
  const wa = phoneDigits(company?.phone);
  return (
    <div className="space-y-4">
      <button type="button" onClick={() => (window.history.length > 1 ? navigate(-1) : navigate(backTo))} className="-ml-1 inline-flex items-center gap-1 rounded-lg px-1 py-1 text-sm font-medium text-zinc-600 hover:text-zinc-900">
        <Svg name="back" className="h-4 w-4" />
        {t(backTo === "/sub/history" ? "subs.site.tabs.history" : "subs.site.tabs.jobs")}
      </button>

      <Card>
        <p className="text-xs font-medium text-zinc-500">{company?.name}</p>
        <div className="mt-1 flex items-start justify-between gap-3">
          <h1 className="min-w-0 text-xl font-semibold leading-snug tracking-tight text-midnight">{job.title}</h1>
          <Status status={job.status} />
        </div>
        {["accepted", "completed", "confirmed"].includes(job.status) && (
          <div className="mt-4">
            <Progress value={job.progress} label={t("subs.progress")} />
          </div>
        )}
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <Fact icon="calendar" label={t("subs.portal.when")}>
            {dates(job)}
          </Fact>
          {job.amount != null && (
            <Fact icon="jobs" label={t("subs.portal.amount")}>
              <span className="font-semibold tabular-nums">{formatMoney(job.amount)}</span>
            </Fact>
          )}
          {job.site_address && (
            <Fact icon="pin" label={t("subs.portal.site")}>
              <span className="whitespace-pre-line">{job.site_address}</span>{" "}
              <a className="whitespace-nowrap font-medium text-indigo-700 underline" href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(job.site_address)}`} target="_blank" rel="noreferrer">
                {t("subs.portal.map")}
              </a>
            </Fact>
          )}
        </div>
        {job.scope && (
          <div className="mt-4 rounded-xl bg-zinc-50 px-3.5 py-3">
            <p className="text-xs font-medium text-zinc-500">{t("subs.portal.scope")}</p>
            <p className="mt-0.5 whitespace-pre-line text-sm text-zinc-800">{job.scope}</p>
          </div>
        )}
        {job.status === "offered" && job.tasks.length > 0 && (
          <div className="mt-4">
            <p className="text-xs font-medium text-zinc-500">{t("subs.portal.tasksOnOffer", { count: job.tasks.length })}</p>
            <ol className="mt-1 list-decimal space-y-0.5 pl-5 text-sm text-zinc-800">
              {job.tasks.map((task) => (
                <li key={task.id}>
                  {task.title}
                  {task.due_date && <span className="text-xs text-zinc-500"> · {t("subs.tasks.due", { date: formatDate(task.due_date) })}</span>}
                </li>
              ))}
            </ol>
          </div>
        )}
        {job.status === "offered" && (
          <div className="mt-5 border-t border-zinc-100 pt-4">
            <OfferActions job={job} />
          </div>
        )}
      </Card>

      {job.status !== "offered" && job.tasks.length > 0 && <Tasks job={job} />}
      {(job.status === "accepted" || job.status === "completed") && <WorkActions job={job} />}

      {job.updates.length > 0 && (
        <Card title={t("subs.site.whatsHappened")}>
          <ol className="relative space-y-4 border-l border-zinc-200 pl-4">
            {job.updates.map((u, i) => (
              <li key={i} className="relative">
                <span className={`absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full ring-4 ring-white ${u.by_you ? "bg-indigo-500" : "bg-amber-500"}`} />
                <p className="text-xs text-zinc-500">
                  <span className="font-medium text-zinc-700">{u.by_you ? t("subs.portal.you") : company?.name}</span> · {t(`subs.event.${u.event}`, { task: u.task_title ?? "" })}
                  {u.event === "progress" && u.progress != null ? ` · ${u.progress}%` : ""} · {formatDateTime(u.created_at, WHEN)}
                </p>
                {u.note && <p className={`mt-1 whitespace-pre-line text-sm ${u.by_you ? "text-zinc-700" : "rounded-lg bg-amber-50 px-2.5 py-1.5 text-amber-900"}`}>{u.note}</p>}
                {u.photo_ids.length > 0 && (
                  <div className="mt-2 flex gap-2 overflow-x-auto">
                    {u.photo_ids.map((pid) => (
                      <Photo key={pid} jobId={job.id} id={pid} />
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ol>
        </Card>
      )}

      {company && (company.phone || company.email) && (
        <Card title={t("subs.site.questions", { company: company.name })}>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            {company.phone && (
              <a href={`tel:${company.phone}`} className="btn btn-secondary gap-2">
                <Svg name="phone" className="h-4 w-4" />
                {t("subs.site.call")}
              </a>
            )}
            {wa && (
              <a href={`https://wa.me/${wa}?text=${encodeURIComponent(t("subs.site.waText", { job: job.title }))}`} target="_blank" rel="noreferrer" className="btn btn-secondary gap-2">
                <svg viewBox="0 0 24 24" className="h-4 w-4 text-emerald-600" fill="currentColor" aria-hidden="true">
                  <path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2Zm5.2 14.1c-.2.6-1.3 1.2-1.8 1.2-.5.1-1 .2-3.3-.7-2.8-1.1-4.6-4-4.7-4.2-.1-.2-1.1-1.5-1.1-2.9s.7-2.1 1-2.4c.3-.3.6-.3.8-.3h.6c.2 0 .4 0 .6.5l.9 2.1c.1.2.1.4 0 .5l-.4.6-.4.4c-.1.1-.3.3-.1.6.2.3.8 1.3 1.7 2.1 1.2 1 2.1 1.3 2.4 1.5.3.1.5.1.6-.1l.9-1c.2-.3.4-.2.6-.1l2 1c.3.1.5.2.5.3.1.2.1.6-.1 1.2Z" />
                </svg>
                WhatsApp
              </a>
            )}
            {company.email && (
              <a href={`mailto:${company.email}?subject=${encodeURIComponent(job.title)}`} className="btn btn-secondary gap-2">
                <Svg name="mail" className="h-4 w-4" />
                {t("subs.site.email")}
              </a>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- account

export function SubAccount() {
  const { t } = useTranslation();
  const { data } = useSub();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(null);
  const out = async (everywhere) => {
    setBusy(everywhere ? "all" : "one");
    try {
      await api.post("/public/sub/sign-out", null, { params: { everywhere } });
    } catch {
      // Signed out here either way.
    }
    store.set(null);
    queryClient.removeQueries({ queryKey: ["sub-me"] });
    toast.success(t(everywhere ? "subs.site.signedOutAll" : "subs.site.signedOut"));
    navigate("/sub/sign-in", { replace: true });
  };
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold tracking-tight text-midnight">{t("subs.site.tabs.account")}</h1>
      <Card>
        <div className="flex items-center gap-3">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-midnight text-lg font-semibold text-white">{(data.name || "?").charAt(0).toUpperCase()}</span>
          <div className="min-w-0">
            <p className="truncate font-semibold text-zinc-900">{data.name}</p>
            <p className="truncate text-sm text-zinc-500">{data.email}</p>
          </div>
        </div>
        <p className="mt-3 text-xs text-zinc-500">{t("subs.site.emailHint")}</p>
      </Card>

      <Card title={t("subs.site.companies", { count: data.companies.length })}>
        <ul className="-my-2 divide-y divide-zinc-100">
          {data.companies.map((c) => (
            <li key={c.id} className="flex items-center gap-3 py-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-sm font-semibold text-indigo-700">{c.name.charAt(0).toUpperCase()}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium text-zinc-900">{c.name}</span>
                <span className="block truncate text-xs text-zinc-500">{t("subs.site.youAre", { name: c.you_are })}</span>
              </span>
              {c.phone && (
                <a href={`tel:${c.phone}`} className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-zinc-500 ring-1 ring-zinc-200 hover:bg-zinc-50" aria-label={t("subs.site.callCompany", { company: c.name })}>
                  <Svg name="phone" className="h-4 w-4" />
                </a>
              )}
            </li>
          ))}
        </ul>
      </Card>

      <Card title={t("subs.site.homeScreen")}>
        <p className="text-sm text-zinc-600">{t("subs.site.homeScreenBody")}</p>
      </Card>

      <div className="grid gap-2 sm:grid-cols-2">
        <button type="button" className="btn btn-secondary" disabled={Boolean(busy)} onClick={() => out(false)}>
          {t("subs.site.signOut")}
        </button>
        <button type="button" className="btn btn-secondary text-red-700" disabled={Boolean(busy)} onClick={() => out(true)}>
          {t("subs.site.signOutAll")}
        </button>
      </div>
      <p className="pt-2 text-center text-xs text-zinc-500">
        {t("subs.site.poweredBy")}{" "}
        <a href="https://yougt.co.za" className="font-medium text-zinc-700 underline">
          yougt.co.za
        </a>
      </p>
    </div>
  );
}

// ---------------------------------------------------------------- signing in

/** Sign in with a 6-digit code emailed to them. From a company's link
 *  (/sub/<token>), their email is already known: one tap sends the code. */
export function SubSignIn() {
  const { t } = useTranslation();
  const { token } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  usePrivatePage(t("subs.site.signInTitle"));
  const [link, setLink] = useState(token ? "loading" : null); // null | "loading" | {name, company_name, email_hint} | "bad"
  const [typed, setTyped] = useState(false); // chose to type an email instead
  const [email, setEmail] = useState("");
  const [sentTo, setSentTo] = useState(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [wait, setWait] = useState(0);
  const codeRef = useRef(null);

  useEffect(() => {
    if (!token) return;
    api
      .get(`/public/sub/link/${encodeURIComponent(token)}`)
      .then((res) => setLink(res.data))
      .catch(() => setLink("bad"));
  }, [token]);
  // Already signed in on this phone: straight to the jobs.
  useEffect(() => {
    if (store.get()) navigate("/sub/jobs", { replace: true });
  }, [navigate]);
  useEffect(() => {
    if (!wait) return;
    const id = setTimeout(() => setWait((s) => s - 1), 1000);
    return () => clearTimeout(id);
  }, [wait]);
  useEffect(() => {
    if (sentTo) codeRef.current?.focus();
  }, [sentTo]);

  const viaLink = link && typeof link === "object" && link.email_hint && !typed;
  const who = viaLink ? { link: token } : { email: email.trim() };

  const start = async (e) => {
    e?.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api.post("/public/sub/sign-in/start", who);
      setSentTo(res.data.sent_to);
      setCode("");
      setWait(30);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const verify = async (value) => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.post("/public/sub/sign-in/verify", { ...who, code: value });
      store.set(res.data.token);
      queryClient.removeQueries({ queryKey: ["sub-me"] });
      navigate(location.state?.from && location.state.from !== "/sub/sign-in" ? location.state.from : "/sub/jobs", { replace: true });
    } catch (err) {
      setError(errorMessage(err));
      setCode("");
      codeRef.current?.focus();
    } finally {
      setBusy(false);
    }
  };

  const onCode = (value) => {
    const digits = value.replace(/\D/g, "").slice(0, 6);
    setCode(digits);
    if (digits.length === 6) verify(digits);
  };

  return (
    <div className="flex min-h-dvh flex-col bg-canvas">
      <div className="pointer-events-none absolute inset-x-0 top-0 h-72 bg-gradient-to-b from-indigo-100/70 via-violet-50/40 to-transparent" aria-hidden="true" />
      <main className="relative mx-auto flex w-full max-w-md flex-1 flex-col justify-center px-4 py-10">
        <div className="mb-6 text-center">
          <BrandMark size="lg" join />
          <h1 className="mt-4 text-2xl font-semibold tracking-tight text-midnight">{t("subs.site.signInHeading")}</h1>
          <p className="mx-auto mt-1.5 max-w-xs text-sm text-zinc-600">{t("subs.site.signInIntro")}</p>
        </div>

        <div className="rounded-2xl bg-white p-5 shadow-pop ring-1 ring-zinc-200/70 sm:p-6">
          {link === "loading" ? (
            <div className="space-y-3" aria-busy="true">
              <div className="h-5 w-2/3 animate-pulse rounded bg-zinc-100" />
              <div className="h-11 animate-pulse rounded-lg bg-zinc-100" />
            </div>
          ) : sentTo ? (
            <div>
              <h2 className="font-semibold text-zinc-900">{t("subs.site.codeHeading")}</h2>
              <p className="mt-1 text-sm text-zinc-600">{t("subs.site.codeSent", { email: sentTo })}</p>
              <label className="mt-4 block">
                <span className="sr-only">{t("subs.site.codeLabel")}</span>
                <input
                  ref={codeRef}
                  className="input !h-14 text-center text-2xl font-semibold tracking-[0.5em] tabular-nums"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="\d{6}"
                  maxLength={6}
                  placeholder="••••••"
                  aria-label={t("subs.site.codeLabel")}
                  value={code}
                  disabled={busy}
                  onChange={(e) => onCode(e.target.value)}
                  data-testid="sub-code"
                />
              </label>
              {error && <p className="mt-2 text-sm text-red-700" role="alert">{error}</p>}
              <button type="button" className="btn btn-primary mt-4 w-full" disabled={busy || code.length !== 6} onClick={() => verify(code)}>
                {busy ? t("subs.site.checking") : t("subs.site.signIn")}
              </button>
              <div className="mt-4 flex items-center justify-between text-sm">
                <button type="button" className="font-medium text-zinc-600 hover:text-zinc-900" onClick={() => (setSentTo(null), setError(null))}>
                  {t("subs.site.changeEmail")}
                </button>
                <button type="button" className="font-medium text-indigo-700 disabled:text-zinc-400" disabled={wait > 0 || busy} onClick={start}>
                  {wait > 0 ? t("subs.site.resendIn", { seconds: wait }) : t("subs.site.resend")}
                </button>
              </div>
              <p className="mt-4 text-xs text-zinc-500">{t("subs.site.codeHelp")}</p>
            </div>
          ) : viaLink ? (
            <div>
              <h2 className="text-lg font-semibold text-zinc-900">{t("subs.portal.hello", { name: link.name.split(" ")[0] })}</h2>
              <p className="mt-1 text-sm text-zinc-600">{t("subs.site.fromLink", { company: link.company_name })}</p>
              {error && <p className="mt-3 text-sm text-red-700" role="alert">{error}</p>}
              <button type="button" className="btn btn-primary mt-5 w-full" disabled={busy} onClick={start}>
                {busy ? t("subs.portal.sending") : t("subs.site.sendTo", { email: link.email_hint })}
              </button>
              <button type="button" className="mt-3 w-full text-center text-sm font-medium text-zinc-600 hover:text-zinc-900" onClick={() => setTyped(true)}>
                {t("subs.site.otherEmail")}
              </button>
            </div>
          ) : (
            <form onSubmit={start}>
              {link === "bad" && <p className="mb-4 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">{t("subs.site.badLink")}</p>}
              {link && typeof link === "object" && !link.email_hint && (
                <p className="mb-4 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">{t("subs.site.noEmailOnFile", { company: link.company_name })}</p>
              )}
              <label className="block">
                <span className="label">{t("subs.site.emailLabel")}</span>
                <input className="input !h-12" type="email" inputMode="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" data-testid="sub-email" />
              </label>
              {error && <p className="mt-2 text-sm text-red-700" role="alert">{error}</p>}
              <button type="submit" className="btn btn-primary mt-4 w-full" disabled={busy || !email.includes("@")}>
                {busy ? t("subs.portal.sending") : t("subs.site.emailMeCode")}
              </button>
              <p className="mt-3 text-xs text-zinc-500">{t("subs.site.emailHelp")}</p>
            </form>
          )}
        </div>

        <p className="mt-6 text-center text-xs text-zinc-500">
          {t("subs.site.notSub")}{" "}
          <Link to="/login" className="font-medium text-zinc-700 underline">
            {t("subs.site.staffSignIn")}
          </Link>
          {" · "}
          <a href="https://yougt.co.za" className="font-medium text-zinc-700 underline">
            yougt.co.za
          </a>
        </p>
      </main>
    </div>
  );
}

/** /sub: to their jobs, or to sign in. */
export function SubHome() {
  return <Navigate to={store.get() ? "/sub/jobs" : "/sub/sign-in"} replace />;
}

export default SubLayout;
