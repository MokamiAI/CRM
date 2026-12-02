import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import apiClient from "../services/apiClient";
import { useAuth } from "../context/AuthContext";
import { PageHeader } from "../components/ui";
import { SecuritySettings } from "../components/Security";
import { errorMessage, formatDate } from "../utils/format";

/** Everyone's own security: two-step sign-in and signed-in devices. Admins
 *  also choose whether the whole team must use two-step sign-in. */
export default function SecurityPage() {
  const { t } = useTranslation();
  const { user } = useAuth();
  return (
    <div className="space-y-6">
      <PageHeader title={t("security.title")} subtitle={t("security.subtitle")} />
      <div className="max-w-3xl space-y-6">
        <SecuritySettings />
        {user?.role === "admin" && <TeamRule />}
      </div>
    </div>
  );
}

function TeamRule() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { data } = useQuery({ queryKey: ["settings"], queryFn: () => apiClient.get("/settings").then((r) => r.data) });
  const save = useMutation({
    mutationFn: (value) => apiClient.patch("/settings", { require_mfa_all: value }).then((r) => r.data),
    onSuccess: (row) => {
      queryClient.setQueryData(["settings"], row);
      toast.success(t(row.require_mfa_all ? "security.teamOn" : "security.teamOff"));
    },
    onError: (err) => toast.error(errorMessage(err)),
  });
  const [confirming, setConfirming] = useState(false);
  if (!data) return null;
  return (
    <section className="card p-4 sm:p-6">
      <h2 className="text-base font-semibold text-zinc-900">{t("security.teamTitle")}</h2>
      <p className="mt-1 text-sm text-zinc-500">{t("security.teamIntro")}</p>
      <label className="mt-4 flex items-start gap-3">
        <input
          type="checkbox"
          className="mt-0.5 h-4 w-4"
          checked={Boolean(data.require_mfa_all)}
          disabled={save.isPending}
          onChange={(e) => (e.target.checked ? setConfirming(true) : save.mutate(false))}
          data-testid="require-mfa-all"
        />
        <span className="text-sm">
          <span className="block font-medium text-zinc-900">{t("security.teamRequire")}</span>
          <span className="text-zinc-500">{t("security.teamRequireHint")}</span>
        </span>
      </label>
      {confirming && (
        <div className="mt-3 rounded-xl bg-amber-50 p-4 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">
          <p>{t("security.teamConfirm")}</p>
          <div className="mt-3 flex gap-2">
            <button type="button" className="btn btn-primary !h-9 !text-sm" onClick={() => (setConfirming(false), save.mutate(true))}>
              {t("security.teamConfirmYes")}
            </button>
            <button type="button" className="btn btn-secondary !h-9 !text-sm" onClick={() => setConfirming(false)}>
              {t("common.cancel")}
            </button>
          </div>
        </div>
      )}
      <p className="mt-4 text-xs text-zinc-500">
        {t("security.teamReset")}{" "}
        <Link to="/settings?tab=team" className="font-medium text-indigo-600 hover:text-indigo-700">
          {t("security.teamLink")}
        </Link>
      </p>
    </section>
  );
}

const SNOOZE = "ygt-mfa-reminder-snoozed";

/** For people without two-step sign-in (who don't have to have it): a
 *  gentle nudge, snoozed for 14 days by "Not now". */
export function MfaReminderBanner() {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [hidden, setHidden] = useState(() => {
    try {
      return Number(localStorage.getItem(SNOOZE) || 0) > Date.now();
    } catch {
      return false;
    }
  });
  if (!user || user.mfa_enabled || hidden) return null;
  const snooze = () => {
    try {
      localStorage.setItem(SNOOZE, String(Date.now() + 14 * 864e5));
    } catch {
      /* shown again next visit */
    }
    setHidden(true);
  };
  return (
    <div className="mb-5 flex flex-wrap items-center gap-3 rounded-xl bg-emerald-50/70 px-4 py-3 ring-1 ring-inset ring-emerald-200/80" role="region" aria-labelledby="mfa-reminder-title">
      <div className="min-w-0 flex-1 basis-72">
        <p id="mfa-reminder-title" className="text-sm font-semibold text-emerald-950">
          {user.mfa_required && user.mfa_setup_deadline
            ? t("mfa.reminder.titleBy", { date: formatDate(user.mfa_setup_deadline) })
            : t(user.mfa_required ? "mfa.reminder.titleRequired" : "mfa.reminder.title")}
        </p>
        <p className="text-sm text-emerald-900/80">{t(user.mfa_required ? "mfa.reminder.bodyRequired" : "mfa.reminder.body")}</p>
      </div>
      <div className="flex gap-2">
        <button type="button" className="btn btn-secondary !h-9 !text-sm" onClick={snooze}>
          {t("mfa.reminder.later")}
        </button>
        <Link to="/security" className="btn btn-primary !h-9 !text-sm">
          {t("mfa.setUp")}
        </Link>
      </div>
    </div>
  );
}
