import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import apiClient from "../services/apiClient";
import { useAuth } from "../context/AuthContext";
import { BrandMark } from "./Brand";
import { Button } from "./ui";
import { errorMessage, formatDate, formatDateTime } from "../utils/format";

/* Two-step sign-in (a code after the password) and signed-in devices.
   - MfaCodeStep: the code step on the sign-in page.
   - MfaSetupScreen: the full-screen setup, when it's required and not done.
   - SecuritySettings: Settings > Security. */

const WHEN = { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" };

/** A 6-digit code box: numbers only, fills from the phone's one-time code. */
function CodeInput({ value, onChange, onComplete, disabled, autoFocus = true, label, recovery = false }) {
  const ref = useRef(null);
  useEffect(() => {
    if (autoFocus) ref.current?.focus();
  }, [autoFocus, recovery]);
  return (
    <input
      ref={ref}
      className={`input !h-14 text-center font-semibold tabular-nums ${recovery ? "text-xl tracking-[0.2em]" : "text-2xl tracking-[0.5em]"}`}
      inputMode={recovery ? "text" : "numeric"}
      autoComplete="one-time-code"
      autoCapitalize="none"
      maxLength={recovery ? 9 : 6}
      placeholder={recovery ? "xxxx-xxxx" : "••••••"}
      aria-label={label}
      value={value}
      disabled={disabled}
      onChange={(e) => {
        const next = recovery ? e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, "") : e.target.value.replace(/\D/g, "").slice(0, 6);
        onChange(next);
        if (!recovery && next.length === 6) onComplete?.(next);
      }}
      data-testid="mfa-code"
    />
  );
}

/** Sign-in, step two: the password was right; now the code. */
export function MfaCodeStep({ mfa, onDone, onBack }) {
  const { t } = useTranslation();
  const { verifyMfa, sendMfaEmail } = useAuth();
  const [method, setMethod] = useState("totp");
  const [code, setCode] = useState("");
  const [remember, setRemember] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sentTo, setSentTo] = useState(null);

  const submit = async (value = code) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await verifyMfa(mfa.token, method, value, remember);
      onDone();
    } catch (err) {
      const status = err?.response?.data?.error_code;
      setError(status === "MFA_SESSION_EXPIRED" ? t("mfa.expired") : errorMessage(err));
      setCode("");
    } finally {
      setBusy(false);
    }
  };
  const emailMe = async () => {
    setBusy(true);
    setError("");
    try {
      setSentTo(await sendMfaEmail(mfa.token));
      setMethod("email");
      setCode("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const title = { totp: t("mfa.step.appTitle"), email: t("mfa.step.emailTitle"), recovery: t("mfa.step.recoveryTitle") }[method];
  const body = { totp: t("mfa.step.appBody"), email: t("mfa.step.emailBody", { email: sentTo ?? "" }), recovery: t("mfa.step.recoveryBody") }[method];
  return (
    <div>
      <span className="mb-4 flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
        <svg viewBox="0 0 24 24" className="h-6 w-6" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 3 5 6v5c0 4.5 3 8.3 7 10 4-1.7 7-5.5 7-10V6l-7-3Z" />
          <path d="m9 12 2 2 4-4" />
        </svg>
      </span>
      <h1 className="text-2xl font-semibold text-zinc-900">{title}</h1>
      <p className="mt-1.5 text-sm text-zinc-500">{body}</p>
      <form
        className="mt-6 space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <CodeInput value={code} onChange={setCode} onComplete={submit} disabled={busy} label={t("mfa.codeLabel")} recovery={method === "recovery"} />
        <label className="flex items-center gap-2.5 text-sm text-zinc-700">
          <input type="checkbox" className="h-4 w-4" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          {t("mfa.remember")}
        </label>
        {error && (
          <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="btn btn-primary w-full" disabled={busy || (method === "recovery" ? code.length < 8 : code.length !== 6)}>
          {busy ? t("mfa.checking") : t("mfa.verify")}
        </button>
      </form>
      <div className="mt-5 space-y-1 border-t border-zinc-100 pt-4 text-sm">
        <p className="text-xs font-medium uppercase tracking-wide text-zinc-400">{t("mfa.step.trouble")}</p>
        {method !== "totp" && (
          <button type="button" className="block py-1.5 font-medium text-indigo-600 hover:text-indigo-700" onClick={() => (setMethod("totp"), setCode(""), setError(""))}>
            {t("mfa.step.useApp")}
          </button>
        )}
        <button type="button" className="block py-1.5 font-medium text-indigo-600 hover:text-indigo-700 disabled:text-zinc-400" disabled={busy} onClick={emailMe}>
          {method === "email" ? t("mfa.step.emailAgain") : t("mfa.step.useEmail")}
        </button>
        {mfa.methods.includes("recovery") && method !== "recovery" && (
          <button type="button" className="block py-1.5 font-medium text-indigo-600 hover:text-indigo-700" onClick={() => (setMethod("recovery"), setCode(""), setError(""))}>
            {t("mfa.step.useRecovery")}
          </button>
        )}
        <button type="button" className="block py-1.5 font-medium text-zinc-500 hover:text-zinc-800" onClick={onBack}>
          {t("mfa.step.back")}
        </button>
      </div>
    </div>
  );
}

/** Scan, confirm with a code, keep the recovery codes. */
function SetupFlow({ onFinished, onCancel }) {
  const { t } = useTranslation();
  const { applyTokens } = useAuth();
  const [setup, setSetup] = useState(null);
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    apiClient
      .post("/auth/mfa/setup")
      .then((r) => setSetup(r.data))
      .catch((err) => setError(errorMessage(err)));
  }, []);

  const confirm = async (value = code) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const { data } = await apiClient.post("/auth/mfa/enable", { code: value });
      await applyTokens(data);
      setCodes(data.recovery_codes);
    } catch (err) {
      setError(errorMessage(err));
      setCode("");
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(codes.join("\n"));
      toast.success(t("mfa.setup.copied"));
      setSaved(true);
    } catch {
      toast.error(t("mfa.setup.copyFailed"));
    }
  };
  const download = () => {
    const blob = new Blob([`YGT recovery codes\n\n${codes.join("\n")}\n\nEach code works once.\n`], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "ygt-recovery-codes.txt";
    a.click();
    URL.revokeObjectURL(url);
    setSaved(true);
  };

  if (codes) {
    return (
      <div>
        <h2 className="text-lg font-semibold text-zinc-900">{t("mfa.setup.codesTitle")}</h2>
        <p className="mt-1 text-sm text-zinc-600">{t("mfa.setup.codesBody")}</p>
        <ul className="mt-4 grid grid-cols-2 gap-2 rounded-xl bg-zinc-50 p-4 font-mono text-sm tabular-nums text-zinc-800 ring-1 ring-inset ring-zinc-200" data-testid="recovery-codes">
          {codes.map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ul>
        <div className="mt-3 grid grid-cols-2 gap-2">
          <Button variant="secondary" onClick={copy}>
            {t("mfa.setup.copy")}
          </Button>
          <Button variant="secondary" onClick={download}>
            {t("mfa.setup.download")}
          </Button>
        </div>
        <label className="mt-4 flex items-start gap-2.5 text-sm text-zinc-700">
          <input type="checkbox" className="mt-0.5 h-4 w-4" checked={saved} onChange={(e) => setSaved(e.target.checked)} />
          {t("mfa.setup.savedThem")}
        </label>
        <Button className="mt-4 w-full" disabled={!saved} onClick={onFinished}>
          {t("mfa.setup.done")}
        </Button>
      </div>
    );
  }

  return (
    <div>
      <ol className="space-y-5">
        <li className="flex gap-3">
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-xs font-semibold text-white">1</span>
          <div className="min-w-0">
            <p className="font-medium text-zinc-900">{t("mfa.setup.step1")}</p>
            <p className="mt-0.5 text-sm text-zinc-500">{t("mfa.setup.step1Body")}</p>
          </div>
        </li>
        <li className="flex gap-3">
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-xs font-semibold text-white">2</span>
          <div className="min-w-0 flex-1">
            <p className="font-medium text-zinc-900">{t("mfa.setup.step2")}</p>
            <div className="mt-3 flex flex-col items-start gap-3 sm:flex-row sm:items-center">
              {setup?.qr ? (
                <img src={setup.qr} alt={t("mfa.setup.qrAlt")} className="h-40 w-40 rounded-xl bg-white p-2 ring-1 ring-zinc-200" data-testid="mfa-qr" />
              ) : (
                <span className="h-40 w-40 animate-pulse rounded-xl bg-zinc-100" />
              )}
              <div className="min-w-0 text-sm text-zinc-600">
                <p>{t("mfa.setup.cantScan")}</p>
                {showKey ? (
                  <p className="mt-1 break-all rounded-lg bg-zinc-50 px-2.5 py-1.5 font-mono text-xs text-zinc-800 ring-1 ring-zinc-200" data-testid="mfa-secret">
                    {setup?.secret.match(/.{1,4}/g)?.join(" ")}
                  </p>
                ) : (
                  <button type="button" className="mt-1 font-medium text-indigo-600 hover:text-indigo-700" onClick={() => setShowKey(true)}>
                    {t("mfa.setup.showKey")}
                  </button>
                )}
              </div>
            </div>
          </div>
        </li>
        <li className="flex gap-3">
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-xs font-semibold text-white">3</span>
          <div className="min-w-0 flex-1">
            <p className="font-medium text-zinc-900">{t("mfa.setup.step3")}</p>
            <div className="mt-2 max-w-xs">
              <CodeInput value={code} onChange={setCode} onComplete={confirm} disabled={busy || !setup} autoFocus={false} label={t("mfa.codeLabel")} />
            </div>
          </div>
        </li>
      </ol>
      {error && (
        <p className="mt-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
          {error}
        </p>
      )}
      <div className="mt-6 flex flex-wrap gap-2">
        <Button disabled={busy || code.length !== 6} onClick={() => confirm()}>
          {busy ? t("mfa.checking") : t("mfa.setup.turnOn")}
        </Button>
        {onCancel && (
          <Button variant="secondary" onClick={onCancel}>
            {t("common.cancel")}
          </Button>
        )}
      </div>
    </div>
  );
}

const LATER = "ygt-mfa-later";

/** Did this person choose "Set up later" since signing in? */
export function useMfaLater(userId) {
  const read = () => {
    try {
      return Boolean(userId) && localStorage.getItem(LATER) === userId;
    } catch {
      return false;
    }
  };
  const [later, setLater] = useState(read);
  useEffect(() => {
    setLater(read());
    const onChange = () => setLater(read());
    window.addEventListener("ygt:mfa-later", onChange);
    return () => window.removeEventListener("ygt:mfa-later", onChange);
  }, [userId]); // eslint-disable-line react-hooks/exhaustive-deps
  return later;
}

function daysLeft(deadline) {
  return Math.max(1, Math.ceil((new Date(deadline).getTime() - Date.now()) / 864e5));
}

/** Required and not set up: asked at each sign-in; "Set up later" until the
 *  deadline, then this is the whole app until it's done. */
export function MfaSetupScreen() {
  const { t } = useTranslation();
  const { user, reloadUser, logout } = useAuth();
  const canWait = !user?.mfa_setup_overdue && user?.mfa_setup_deadline;
  const later = () => {
    try {
      localStorage.setItem(LATER, user.id);
    } catch {
      /* shown again next time */
    }
    window.dispatchEvent(new Event("ygt:mfa-later"));
  };
  return (
    <div className="min-h-dvh bg-canvas">
      <div className="mx-auto max-w-xl px-4 py-10">
        <div className="mb-6 flex items-center gap-3">
          <BrandMark size="md" />
          <div>
            <p className="text-sm font-semibold text-midnight">YGT</p>
            <p className="text-xs text-zinc-500">{user?.email}</p>
          </div>
        </div>
        <div className="rounded-2xl bg-white p-5 shadow-pop ring-1 ring-zinc-200/70 sm:p-7">
          <h1 className="text-2xl font-semibold tracking-tight text-midnight">{t("mfa.setup.title")}</h1>
          <p className="mt-1.5 text-sm text-zinc-600">{t(user?.is_account_owner || user?.role === "admin" ? "mfa.setup.whyAdmin" : "mfa.setup.whyCompany")}</p>
          {canWait ? (
            <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">
              {t("mfa.setup.deadline", { date: formatDate(user.mfa_setup_deadline) })}
            </p>
          ) : (
            <p className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 ring-1 ring-inset ring-red-200">{t("mfa.setup.overdue")}</p>
          )}
          <div className="mt-6">
            <SetupFlow onFinished={() => reloadUser()} />
          </div>
        </div>
        {canWait && (
          <button type="button" className="btn btn-secondary mt-4 w-full" onClick={later} data-testid="mfa-later">
            {t("mfa.setup.later", { count: daysLeft(user.mfa_setup_deadline) })}
          </button>
        )}
        <p className="mt-5 text-center text-xs text-zinc-500">
          {t(canWait ? "mfa.setup.orLogout" : "mfa.setup.lost")}{" "}
          <button type="button" className="font-medium text-zinc-700 underline" onClick={logout}>
            {t("nav.logout")}
          </button>
        </p>
      </div>
    </div>
  );
}

function Section({ title, intro, children }) {
  return (
    <section className="card p-4 sm:p-6">
      <h2 className="text-base font-semibold text-zinc-900">{title}</h2>
      {intro && <p className="mt-1 text-sm text-zinc-500">{intro}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

/** Asks for a current code, then does something (new codes, turn off). */
function CodeConfirm({ action, label, danger = false, onDone, onCancel }) {
  const { t } = useTranslation();
  const [code, setCode] = useState("");
  const [method, setMethod] = useState("totp");
  const run = useMutation({
    mutationFn: () => apiClient.post(action, { code, method }).then((r) => r.data),
    onSuccess: onDone,
    onError: (err) => {
      toast.error(errorMessage(err));
      setCode("");
    },
  });
  return (
    <div className="mt-3 max-w-sm space-y-3 rounded-xl bg-zinc-50 p-4 ring-1 ring-inset ring-zinc-200">
      <p className="text-sm text-zinc-700">{method === "recovery" ? t("mfa.step.recoveryBody") : t("mfa.confirmWithCode")}</p>
      <CodeInput value={code} onChange={setCode} disabled={run.isPending} label={t("mfa.codeLabel")} recovery={method === "recovery"} />
      <button type="button" className="text-xs font-medium text-indigo-600" onClick={() => (setMethod(method === "recovery" ? "totp" : "recovery"), setCode(""))}>
        {method === "recovery" ? t("mfa.step.useApp") : t("mfa.step.useRecovery")}
      </button>
      <div className="flex gap-2">
        <Button variant={danger ? "danger" : "primary"} disabled={run.isPending || code.length < 6} onClick={() => run.mutate()}>
          {label}
        </Button>
        <Button variant="secondary" onClick={onCancel}>
          {t("common.cancel")}
        </Button>
      </div>
    </div>
  );
}

/** Settings > Security: two-step sign-in and where you're signed in. */
export function SecuritySettings() {
  const { t } = useTranslation();
  const { user, reloadUser } = useAuth();
  const queryClient = useQueryClient();
  const [mode, setMode] = useState(null); // setup | codes | off
  const [newCodes, setNewCodes] = useState(null);
  const { data: devices = [] } = useQuery({ queryKey: ["devices"], queryFn: () => apiClient.get("/auth/devices").then((r) => r.data) });
  const signOut = useMutation({
    mutationFn: (id) => (id ? apiClient.delete(`/auth/devices/${id}`) : apiClient.post("/auth/devices/sign-out-others")),
    onSuccess: (_, id) => {
      queryClient.invalidateQueries({ queryKey: ["devices"] });
      toast.success(t(id ? "security.signedOutOne" : "security.signedOutOthers"));
    },
    onError: (err) => toast.error(errorMessage(err)),
  });

  return (
    <div className="space-y-6">
      <Section title={t("mfa.title")} intro={t("mfa.intro")}>
        {user?.mfa_enabled ? (
          <>
            <p className="flex items-center gap-2 text-sm font-medium text-emerald-700">
              <span className="h-2 w-2 rounded-full bg-emerald-500" />
              {t("mfa.on")}
            </p>
            <p className="mt-1 text-sm text-zinc-500">{t("mfa.codesLeft", { count: user.recovery_codes_left })}</p>
            {newCodes ? (
              <div className="mt-3 max-w-sm">
                <p className="text-sm text-zinc-700">{t("mfa.setup.codesBody")}</p>
                <ul className="mt-2 grid grid-cols-2 gap-2 rounded-xl bg-zinc-50 p-4 font-mono text-sm text-zinc-800 ring-1 ring-inset ring-zinc-200">
                  {newCodes.map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
                <Button variant="secondary" className="mt-3" onClick={() => setNewCodes(null)}>
                  {t("mfa.setup.done")}
                </Button>
              </div>
            ) : mode === "codes" ? (
              <CodeConfirm action="/auth/mfa/recovery-codes" label={t("mfa.newCodes")} onCancel={() => setMode(null)} onDone={(data) => (setNewCodes(data.recovery_codes), setMode(null), reloadUser())} />
            ) : mode === "off" ? (
              <CodeConfirm action="/auth/mfa/disable" label={t("mfa.turnOff")} danger onCancel={() => setMode(null)} onDone={() => (setMode(null), reloadUser(), toast.success(t("mfa.turnedOff")))} />
            ) : (
              <div className="mt-4 flex flex-wrap gap-2">
                <Button variant="secondary" onClick={() => setMode("codes")}>
                  {t("mfa.newCodes")}
                </Button>
                {!user.mfa_required && (
                  <Button variant="secondary" onClick={() => setMode("off")}>
                    {t("mfa.turnOff")}
                  </Button>
                )}
              </div>
            )}
            {user.mfa_required && <p className="mt-3 text-xs text-zinc-500">{t("mfa.requiredNote")}</p>}
          </>
        ) : mode === "setup" ? (
          <SetupFlow onCancel={() => setMode(null)} onFinished={() => (setMode(null), reloadUser(), queryClient.invalidateQueries({ queryKey: ["devices"] }), toast.success(t("mfa.turnedOn")))} />
        ) : (
          <>
            <p className="flex items-center gap-2 text-sm font-medium text-amber-700">
              <span className="h-2 w-2 rounded-full bg-amber-500" />
              {t("mfa.off")}
            </p>
            <p className="mt-1 text-sm text-zinc-500">{t(user?.mfa_required ? "mfa.offRequired" : "mfa.offOptional")}</p>
            <Button className="mt-4" onClick={() => setMode("setup")}>
              {t("mfa.setUp")}
            </Button>
          </>
        )}
      </Section>

      <Section title={t("security.devices")} intro={t("security.devicesIntro")}>
        <ul className="divide-y divide-zinc-100 rounded-xl ring-1 ring-zinc-200/80" data-testid="devices">
          {devices.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-zinc-100 text-zinc-500">
                <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
                  {/Android|iPhone/.test(d.label) ? <path d="M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Zm3 15h2" /> : <path d="M4 5h16v11H4zM2 19h20" />}
                </svg>
              </span>
              <span className="min-w-[10rem] flex-1">
                <span className="block text-sm font-medium text-zinc-900">
                  {d.label}
                  {d.current && <span className="ml-2 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-200">{t("security.thisDevice")}</span>}
                </span>
                <span className="block text-xs text-zinc-500">
                  {t("security.lastSeen", { when: formatDateTime(d.last_seen_at, WHEN) })}
                  {d.ip && ` · ${d.ip}`}
                  {d.trusted && ` · ${t("security.remembered")}`}
                </span>
              </span>
              {!d.current && (
                <Button variant="secondary" className="!h-8 !px-2.5 !text-xs" disabled={signOut.isPending} onClick={() => signOut.mutate(d.id)}>
                  {t("security.signOut")}
                </Button>
              )}
            </li>
          ))}
        </ul>
        {devices.length > 1 && (
          <Button variant="secondary" className="mt-3" disabled={signOut.isPending} onClick={() => window.confirm(t("security.signOutOthersConfirm")) && signOut.mutate(null)}>
            {t("security.signOutOthers")}
          </Button>
        )}
      </Section>
    </div>
  );
}
