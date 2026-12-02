import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";
import apiClient from "../services/apiClient";
import { useCompany, useDeals, useSubcontractJob, useSubcontractJobs, useSubcontractors, useTeamMap } from "../hooks/useApi";
import Sheet from "./Sheet";
import { Button, Field, StatusBadge } from "./ui";
import { errorMessage, formatDate, formatDateTime, formatMoney, formatShortDate, todayISO } from "../utils/format";

// When an update was posted: "1 Dec, 14:05".
const WHEN = { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" };

// ---------- Small shared pieces ----------

/** A South African number as WhatsApp wants it: 082 555 0101 -> 27825550101. */
export function waNumber(phone) {
  let digits = String(phone ?? "").replace(/\D/g, "");
  if (digits.startsWith("00")) digits = digits.slice(2);
  if (digits.startsWith("0")) digits = `27${digits.slice(1)}`;
  return digits.length >= 9 ? digits : "";
}

/** Opens WhatsApp on this phone or computer with the message ready to send. */
export function whatsappUrl(phone, text) {
  const number = waNumber(phone);
  return `https://wa.me/${number}?text=${encodeURIComponent(text)}`;
}

export function offerText(t, { job, company, link }) {
  const lines = [
    t("subs.wa.offer", { company: company ?? "", title: job.title }),
    t("subs.wa.starts", { date: formatDate(job.start_date) }),
    job.site_address ? t("subs.wa.site", { site: job.site_address }) : null,
    job.amount != null ? t("subs.wa.amount", { amount: formatMoney(job.amount) }) : null,
    "",
    t("subs.wa.link", { link }),
  ];
  return lines.filter((line) => line !== null).join("\n");
}

/** After the office sends work back: a toast offering to say so on WhatsApp too. */
export function offerWhatsApp(t, job, message) {
  if (!job?.supplier_phone || !waNumber(job.supplier_phone)) return undefined;
  return {
    label: t("subs.wa.tellThem"),
    onClick: () => window.open(whatsappUrl(job.supplier_phone, message), "_blank", "noopener"),
  };
}

export function linkText(t, { name, company, link }) {
  return t("subs.wa.linkOnly", { name: name ?? "", company: company ?? "", link });
}

/** Offered, under way, done (to check), confirmed, declined, withdrawn. */
export function JobStatus({ status }) {
  return <StatusBadge status={status === "accepted" ? "under_way" : status} />;
}

export function ProgressBar({ value, className = "" }) {
  const { t } = useTranslation();
  return (
    <div className={`flex items-center gap-2 ${className}`}>
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-zinc-100" role="progressbar" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100} aria-label={t("subs.progress")}>
        <div className="h-full rounded-full bg-indigo-500 transition-[width] duration-300" style={{ width: `${value}%` }} />
      </div>
      <span className="w-9 text-right text-xs tabular-nums text-zinc-500">{value}%</span>
    </div>
  );
}

/** A photo behind sign-in: fetched with the person's token, shown from memory. */
export function AuthImage({ src, alt, className }) {
  const [url, setUrl] = useState(null);
  useEffect(() => {
    let revoked = false;
    let objectUrl;
    apiClient
      .get(src, { responseType: "blob" })
      .then(({ data }) => {
        if (revoked) return;
        objectUrl = URL.createObjectURL(data);
        setUrl(objectUrl);
      })
      .catch(() => {});
    return () => {
      revoked = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [src]);
  return url ? (
    <a href={url} target="_blank" rel="noreferrer">
      <img src={url} alt={alt} className={className} />
    </a>
  ) : (
    <div className={`${className} animate-pulse bg-zinc-100`} aria-hidden="true" />
  );
}

async function download(url, filename) {
  const { data } = await apiClient.get(url, { responseType: "blob" });
  const objectUrl = URL.createObjectURL(data);
  const a = document.createElement("a");
  a.href = objectUrl;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

export function DocumentStatus({ doc }) {
  const { t } = useTranslation();
  if (!doc.expires_on) return <span className="text-xs text-zinc-500">{t("subs.docs.noExpiry")}</span>;
  const today = todayISO();
  const days = Math.round((new Date(doc.expires_on) - new Date(today)) / 86400000);
  if (days < 0) return <span className="rounded-full bg-red-50 px-2 py-0.5 text-xs font-medium text-red-700 ring-1 ring-inset ring-red-200/70">{t("subs.docs.expired", { date: formatShortDate(doc.expires_on) })}</span>;
  if (days <= 30) return <span className="rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800 ring-1 ring-inset ring-amber-200/70">{t("subs.docs.expires", { date: formatShortDate(doc.expires_on) })}</span>;
  return <span className="text-xs text-zinc-500">{t("subs.docs.validUntil", { date: formatShortDate(doc.expires_on) })}</span>;
}

/** The list's warning: documents expired, or the next one due soon. */
export function ComplianceBadge({ sub }) {
  const { t } = useTranslation();
  if (sub.expired) return <span className="shrink-0 rounded-full bg-red-50 px-2 py-0.5 text-xs font-medium text-red-700 ring-1 ring-inset ring-red-200/70">{t("subs.docs.expiredCount", { count: sub.expired })}</span>;
  if (sub.expiring) return <span className="shrink-0 rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800 ring-1 ring-inset ring-amber-200/70">{t("subs.docs.expires", { date: formatShortDate(sub.next_expiry) })}</span>;
  return null;
}

// ---------- Adding and editing a subcontractor ----------

export const EMPTY_SUB = { name: "", contact_name: "", email: "", phone: "", trade: "", areas: "", rates: "", tax_number: "", address: "", notes: "" };

export function SubcontractorSheet({ sub, onClose, onSaved }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [form, setForm] = useState(EMPTY_SUB);
  const [loadedFor, setLoadedFor] = useState(null);
  if (sub && loadedFor !== sub) {
    setLoadedFor(sub);
    setForm(Object.fromEntries(Object.keys(EMPTY_SUB).map((k) => [k, sub[k] ?? ""])));
  }
  const isNew = sub && !sub.id;
  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }));
  const save = useMutation({
    mutationFn: () => (isNew ? apiClient.post("/subcontractors", form) : apiClient.patch(`/subcontractors/${sub.id}`, form)).then((r) => r.data),
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: ["subcontractors"] });
      queryClient.invalidateQueries({ queryKey: ["subcontractor-trades"] });
      queryClient.setQueryData(["subcontractor", saved.id], saved);
      toast.success(t("subs.saved"));
      onClose();
      onSaved?.(saved);
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  const input = (field, { hint, ...props } = {}) => (
    <Field key={field} label={t(`subs.fields.${field}`)} hint={hint}>
      <input className="input" value={form[field]} onChange={set(field)} {...props} />
    </Field>
  );
  return (
    <Sheet
      open={Boolean(sub)}
      onClose={onClose}
      title={t(isNew ? "subs.add" : "subs.edit")}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button disabled={!form.name.trim() || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? t("common.saving") : t("common.save")}
          </Button>
        </>
      }
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (form.name.trim()) save.mutate();
        }}
      >
        {input("name", { required: true, maxLength: 255, autoComplete: "organization" })}
        <div className="grid gap-4 sm:grid-cols-2">
          {input("trade", { maxLength: 80, placeholder: t("subs.fields.tradePlaceholder"), list: "subcontractor-trades" })}
          {input("areas", { maxLength: 255, placeholder: t("subs.fields.areasPlaceholder") })}
        </div>
        <TradeSuggestions />
        <div className="grid gap-4 sm:grid-cols-2">
          {input("contact_name", { maxLength: 255 })}
          {input("phone", { type: "tel", maxLength: 50, hint: t("subs.fields.phoneHint") })}
        </div>
        {input("email", { type: "email", maxLength: 255 })}
        <Field label={t("subs.fields.rates")} hint={t("subs.fields.ratesHint")}>
          <textarea className="input" rows={2} maxLength={2000} value={form.rates} onChange={set("rates")} />
        </Field>
        {input("tax_number", { maxLength: 100 })}
        <Field label={t("subs.fields.notes")}>
          <textarea className="input" rows={2} value={form.notes} onChange={set("notes")} />
        </Field>
      </form>
    </Sheet>
  );
}

const COMMON_TRADES = ["Plumbing", "Electrical", "Building", "Painting", "Tiling", "Carpentry", "Roofing", "Ceilings and drywall", "Welding", "Glazing", "Civil works", "Transport", "Site support"];

function TradeSuggestions() {
  const { data } = useSubcontractors({ include_inactive: true });
  const trades = useMemo(() => [...new Set([...(data ?? []).map((s) => s.trade).filter(Boolean), ...COMMON_TRADES])], [data]);
  return (
    <datalist id="subcontractor-trades">
      {trades.map((trade) => (
        <option key={trade} value={trade} />
      ))}
    </datalist>
  );
}

// ---------- Documents ----------

export const DOCUMENT_KINDS = ["tax_clearance", "coida", "cidb", "public_liability", "other"];

export function DocumentSheet({ subId, open, onClose }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const blank = { kind: "tax_clearance", label: "", reference: "", expires_on: "" };
  const [form, setForm] = useState(blank);
  const [file, setFile] = useState(null);
  useEffect(() => {
    if (open) {
      setForm(blank);
      setFile(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }));
  const save = useMutation({
    mutationFn: () => {
      const body = new FormData();
      Object.entries(form).forEach(([k, v]) => v && body.append(k, v));
      if (file) body.append("file", file);
      return apiClient.post(`/subcontractors/${subId}/documents`, body).then((r) => r.data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["subcontractor", subId] });
      queryClient.invalidateQueries({ queryKey: ["subcontractors"] });
      toast.success(t("subs.docs.added"));
      onClose();
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  const needsLabel = form.kind === "other" && !form.label.trim();
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={t("subs.docs.add")}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button disabled={needsLabel || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? t("common.saving") : t("common.save")}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label={t("subs.docs.kind")}>
          <select className="input" value={form.kind} onChange={set("kind")}>
            {DOCUMENT_KINDS.map((kind) => (
              <option key={kind} value={kind}>
                {t(`subs.docs.kinds.${kind}`)}
              </option>
            ))}
          </select>
        </Field>
        {(form.kind === "other" || form.kind === "cidb") && (
          <Field label={t(form.kind === "cidb" ? "subs.docs.grade" : "subs.docs.label")}>
            <input className="input" maxLength={120} value={form.label} onChange={set("label")} placeholder={form.kind === "cidb" ? "3CE" : ""} />
          </Field>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t("subs.docs.reference")}>
            <input className="input" maxLength={120} value={form.reference} onChange={set("reference")} />
          </Field>
          <Field label={t("subs.docs.expiresOn")} hint={t("subs.docs.expiresHint")}>
            <input className="input" type="date" value={form.expires_on} onChange={set("expires_on")} />
          </Field>
        </div>
        <Field label={t("subs.docs.file")} hint={t("subs.docs.fileHint")}>
          <input className="block w-full text-sm text-zinc-600 file:mr-3 file:rounded-md file:border-0 file:bg-zinc-100 file:px-3 file:py-2 file:text-sm file:font-medium file:text-zinc-800" type="file" accept=".pdf,.jpg,.jpeg,.png,.webp,.heic,.doc,.docx" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </Field>
      </div>
    </Sheet>
  );
}

export function DocumentRow({ doc, canWrite, subId }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const remove = useMutation({
    mutationFn: () => apiClient.delete(`/subcontractor-documents/${doc.id}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["subcontractor", subId] });
      queryClient.invalidateQueries({ queryKey: ["subcontractors"] });
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  const name = doc.kind === "other" ? doc.label : t(`subs.docs.kinds.${doc.kind}`) + (doc.kind === "cidb" && doc.label ? ` ${doc.label}` : "");
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-zinc-900">{name}</p>
        <p className="truncate text-xs text-zinc-500">{[doc.reference, doc.filename].filter(Boolean).join(" · ") || t("subs.docs.noFile")}</p>
      </div>
      <DocumentStatus doc={doc} />
      <div className="flex gap-1">
        {doc.filename && (
          <Button variant="secondary" className="!h-8 !px-2.5 !text-xs" onClick={() => download(`/subcontractor-documents/${doc.id}/file`, doc.filename).catch((e) => toast.error(errorMessage(e)))}>
            {t("subs.docs.download")}
          </Button>
        )}
        {canWrite && (
          <Button
            variant="secondary"
            className="!h-8 !px-2.5 !text-xs"
            disabled={remove.isPending}
            onClick={() => window.confirm(t("subs.docs.removeConfirm")) && remove.mutate()}
          >
            {t("common.delete")}
          </Button>
        )}
      </div>
    </li>
  );
}

// ---------- Offering a job ----------

function blankJob(dealId) {
  return { title: "", scope: "", site_address: "", start_date: todayISO(), end_date: "", amount: "", deal_id: dealId ?? "", send_email: true };
}

/** Offer work to one or more subcontractors; each gets their own job. */
export function OfferJobSheet({ open, onClose, dealId, presetSubIds = [], defaultTitle = "" }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { data: company } = useCompany();
  const { data: subs = [] } = useSubcontractors({}, { enabled: open });
  const { data: deals = [] } = useDeals({ status: "all" });
  const [form, setForm] = useState(blankJob(dealId));
  const [chosen, setChosen] = useState(presetSubIds);
  const [trade, setTrade] = useState("");
  const [sent, setSent] = useState(null);
  const [tasks, setTasks] = useState([]);
  useEffect(() => {
    if (open) {
      setTasks([]);
      setForm({ ...blankJob(dealId), title: defaultTitle });
      setChosen(presetSubIds);
      setTrade("");
      setSent(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));
  const trades = [...new Set(subs.map((s) => s.trade).filter(Boolean))].sort();
  const shown = subs.filter((s) => !trade || s.trade === trade || chosen.includes(s.id));
  const projects = deals.filter((d) => d.stage !== "lost" || d.id === form.deal_id);
  const toggle = (id) => setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
  const offer = useMutation({
    mutationFn: () =>
      apiClient
        .post("/subcontract-jobs", {
          ...form,
          supplier_ids: chosen,
          deal_id: form.deal_id || null,
          end_date: form.end_date || null,
          amount: form.amount === "" ? null : form.amount,
          scope: form.scope || null,
          site_address: form.site_address || null,
          tasks: tasks.map((task) => ({ title: task.title, due_date: task.due_date || null })),
        })
        .then((r) => r.data),
    onSuccess: (jobs) => {
      queryClient.invalidateQueries({ queryKey: ["subcontract-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["subcontractors"] });
      setSent(jobs);
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  const ready = chosen.length > 0 && form.title.trim() && form.start_date;

  if (sent) {
    return (
      <Sheet open={open} onClose={onClose} title={t("subs.offer.sentTitle", { count: sent.length })} footer={<Button onClick={onClose}>{t("subs.done")}</Button>}>
        <p className="mb-4 text-sm text-zinc-600">{t("subs.offer.sentBody")}</p>
        <ul className="divide-y divide-zinc-100 rounded-lg ring-1 ring-zinc-200/80">
          {sent.map((job) => (
            <li key={job.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium text-zinc-900">{job.supplier_name}</p>
                <p className="text-xs text-zinc-500">{job.emailed ? t("subs.offer.emailed") : t("subs.offer.notEmailed")}</p>
              </div>
              <WhatsAppButton phone={job.supplier_phone} text={offerText(t, { job, company: company?.company_name, link: job.link_url })} />
            </li>
          ))}
        </ul>
      </Sheet>
    );
  }

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={t("subs.offer.title")}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button disabled={!ready || offer.isPending} onClick={() => offer.mutate()}>
            {offer.isPending ? t("common.saving") : t("subs.offer.send", { count: chosen.length || 1 })}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div>
          <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
            <span className="label !mb-0">{t("subs.offer.who")}</span>
            {trades.length > 1 && (
              <select className="input !h-8 !w-auto !py-0 text-xs" value={trade} onChange={(e) => setTrade(e.target.value)} aria-label={t("subs.trade")}>
                <option value="">{t("subs.allTrades")}</option>
                {trades.map((x) => (
                  <option key={x} value={x}>
                    {x}
                  </option>
                ))}
              </select>
            )}
          </div>
          {subs.length === 0 ? (
            <p className="rounded-lg bg-zinc-50 px-3 py-3 text-sm text-zinc-600">
              {t("subs.offer.noSubs")}{" "}
              <Link to="/subcontractors?add=1" className="font-medium text-indigo-700 hover:underline" onClick={onClose}>
                {t("subs.add")}
              </Link>
            </p>
          ) : (
            <ul className="max-h-52 divide-y divide-zinc-100 overflow-y-auto rounded-lg ring-1 ring-zinc-200/80">
              {shown.map((s) => (
                <li key={s.id}>
                  <label className="flex cursor-pointer items-center gap-3 px-3 py-2.5 hover:bg-zinc-50">
                    <input type="checkbox" className="h-4 w-4" checked={chosen.includes(s.id)} onChange={() => toggle(s.id)} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-medium text-zinc-900">{s.name}</span>
                      <span className="block truncate text-xs text-zinc-500">{[s.trade, s.areas].filter(Boolean).join(" · ")}</span>
                    </span>
                    <ComplianceBadge sub={s} />
                  </label>
                </li>
              ))}
            </ul>
          )}
          {chosen.length > 1 && <p className="mt-1.5 text-xs text-zinc-500">{t("subs.offer.eachOwn")}</p>}
        </div>
        <Field label={t("subs.job.title")}>
          <input className="input" maxLength={255} value={form.title} onChange={set("title")} placeholder={t("subs.job.titlePlaceholder")} />
        </Field>
        {!dealId && (
          <Field label={t("subs.job.project")} hint={t("subs.job.projectHint")}>
            <select className="input" value={form.deal_id} onChange={set("deal_id")}>
              <option value="">{t("subs.job.noProject")}</option>
              {projects.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.title}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field label={t("subs.job.scope")}>
          <textarea className="input" rows={3} maxLength={5000} value={form.scope} onChange={set("scope")} placeholder={t("subs.job.scopePlaceholder")} />
        </Field>
        <Field label={t("subs.job.site")}>
          <textarea className="input" rows={2} maxLength={1000} value={form.site_address} onChange={set("site_address")} />
        </Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label={t("subs.job.start")}>
            <input className="input" type="date" value={form.start_date} onChange={set("start_date")} />
          </Field>
          <Field label={t("subs.job.end")}>
            <input className="input" type="date" min={form.start_date} value={form.end_date} onChange={set("end_date")} />
          </Field>
        </div>
        <Field label={t("subs.job.amount")} hint={t("subs.job.amountHint")}>
          <input className="input" type="number" inputMode="decimal" min="0" step="0.01" value={form.amount} onChange={set("amount")} />
        </Field>
        <TaskDrafts tasks={tasks} setTasks={setTasks} minDate={form.start_date} />
        <label className="flex items-start gap-2 text-sm text-zinc-700">
          <input type="checkbox" className="mt-0.5 h-4 w-4" checked={form.send_email} onChange={set("send_email")} />
          <span>
            {t("subs.offer.email")}
            <span className="block text-xs text-zinc-500">{t("subs.offer.emailHint")}</span>
          </span>
        </label>
      </div>
    </Sheet>
  );
}

/** The tasks typed in while offering a job (each subcontractor gets a copy). */
function TaskDrafts({ tasks, setTasks, minDate }) {
  const { t } = useTranslation();
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const add = () => {
    if (!title.trim()) return;
    setTasks((list) => [...list, { key: `${Date.now()}-${list.length}`, title: title.trim(), due_date: due }]);
    setTitle("");
    setDue("");
  };
  return (
    <div>
      <span className="label">{t("subs.tasks.title")}</span>
      <p className="-mt-1 mb-2 text-xs text-zinc-500">{t("subs.tasks.offerHint")}</p>
      {tasks.length > 0 && (
        <ol className="mb-2 divide-y divide-zinc-100 rounded-lg ring-1 ring-zinc-200/80">
          {tasks.map((task, i) => (
            <li key={task.key} className="flex items-center gap-2 px-3 py-2 text-sm">
              <span className="w-5 shrink-0 text-xs tabular-nums text-zinc-400">{i + 1}.</span>
              <span className="min-w-0 flex-1 break-words text-zinc-900">{task.title}</span>
              {task.due_date && <span className="shrink-0 text-xs text-zinc-500">{t("subs.tasks.due", { date: formatShortDate(task.due_date) })}</span>}
              <button type="button" aria-label={t("subs.tasks.remove", { task: task.title })} onClick={() => setTasks((list) => list.filter((x) => x.key !== task.key))} className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700">
                ×
              </button>
            </li>
          ))}
        </ol>
      )}
      <div className="flex flex-wrap gap-2">
        <input
          className="input min-w-0 flex-[2_1_12rem]"
          maxLength={255}
          value={title}
          placeholder={t("subs.tasks.placeholder")}
          aria-label={t("subs.tasks.new")}
          onChange={(e) => setTitle(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              add();
            }
          }}
        />
        <input className="input min-w-0 flex-[1_1_8rem]" type="date" min={minDate} value={due} onChange={(e) => setDue(e.target.value)} aria-label={t("subs.tasks.dueOptional")} />
        <Button variant="secondary" disabled={!title.trim()} onClick={add}>
          {t("subs.tasks.add")}
        </Button>
      </div>
    </div>
  );
}

/** A job's tasks, for the company: who added each, what's done, what's late. */
function JobTasks({ job, canWrite, onChanged }) {
  const { t } = useTranslation();
  const team = useTeamMap();
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const [reopening, setReopening] = useState(null);
  const [reason, setReason] = useState("");
  const editable = canWrite && ["offered", "accepted"].includes(job.status);
  const change = useMutation({
    mutationFn: ({ method, url, body }) => apiClient({ method, url, data: body }).then((r) => r.data),
    onSuccess: (data, { done }) => {
      onChanged(data);
      setTitle("");
      setDue("");
      setReopening(null);
      setReason("");
      if (done === "subs.tasks.reopened") {
        toast.success(t(done), {
          action: offerWhatsApp(t, job, t("subs.wa.taskBack", { job: job.title, reason: reason.trim(), link: job.link_url ?? "" })),
          duration: 10000,
        });
      } else if (done) toast.success(t(done));
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  if (!job.tasks.length && !editable) return null;
  const add = () => title.trim() && change.mutate({ method: "post", url: `/subcontract-jobs/${job.id}/tasks`, body: { title: title.trim(), due_date: due || null }, done: "subs.tasks.added" });
  return (
    <div>
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-zinc-900">{t("subs.tasks.title")}</h3>
        {job.tasks.length > 0 && <span className="text-xs tabular-nums text-zinc-500">{t("subs.tasks.count", { done: job.tasks_done, total: job.tasks_total })}</span>}
      </div>
      {job.tasks.length > 0 && (
        <ul className="divide-y divide-zinc-100 rounded-lg ring-1 ring-zinc-200/80">
          {job.tasks.map((task) => {
            const by = team.get(task.created_by)?.full_name;
            return (
              <li key={task.id} className="px-3 py-2.5">
                <div className="flex items-start gap-2.5">
                  <span
                    className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full ring-1 ring-inset ${task.done_at ? "bg-emerald-500 text-white ring-emerald-500" : task.overdue ? "ring-red-300" : "ring-zinc-300"}`}
                    aria-label={t(task.done_at ? "subs.tasks.isDone" : "subs.tasks.isOpen")}
                    role="img"
                  >
                    {task.done_at && (
                      <svg viewBox="0 0 16 16" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
                        <path d="m3.5 8.5 3 3 6-7" />
                      </svg>
                    )}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className={`break-words text-sm ${task.done_at ? "text-zinc-500 line-through decoration-zinc-300" : "text-zinc-900"}`}>{task.title}</p>
                    <p className="text-xs text-zinc-500">
                      {task.done_at
                        ? t("subs.tasks.doneAt", { when: formatDateTime(task.done_at, WHEN) })
                        : task.due_date
                          ? <span className={task.overdue ? "font-medium text-red-700" : ""}>{t(task.overdue ? "subs.tasks.overdue" : "subs.tasks.due", { date: formatShortDate(task.due_date) })}</span>
                          : t("subs.tasks.noDue")}
                      {by ? ` · ${t("subs.tasks.addedBy", { name: by })}` : ""}
                    </p>
                    {task.done_note && <p className="mt-0.5 whitespace-pre-line text-xs text-zinc-700">{task.done_note}</p>}
                  </div>
                  {canWrite && task.done_at && ["accepted", "completed"].includes(job.status) && reopening !== task.id && (
                    <button type="button" className="shrink-0 text-xs font-medium text-zinc-500 hover:text-zinc-900" onClick={() => setReopening(task.id)}>
                      {t("subs.tasks.reopen")}
                    </button>
                  )}
                  {editable && !task.done_at && (
                    <button
                      type="button"
                      aria-label={t("subs.tasks.remove", { task: task.title })}
                      disabled={change.isPending}
                      onClick={() => window.confirm(t("subs.tasks.removeConfirm", { task: task.title })) && change.mutate({ method: "delete", url: `/subcontract-tasks/${task.id}`, done: "subs.tasks.removed" })}
                      className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
                    >
                      ×
                    </button>
                  )}
                </div>
                {reopening === task.id && (
                  <div className="mt-2 space-y-2 pl-7">
                    <textarea className="input" rows={2} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} placeholder={t("subs.tasks.reopenReason")} aria-label={t("subs.tasks.reopenReason")} autoFocus />
                    <div className="flex justify-end gap-2">
                      <Button variant="secondary" className="!h-8 !px-2.5 !text-xs" onClick={() => setReopening(null)}>
                        {t("common.cancel")}
                      </Button>
                      <Button className="!h-8 !px-2.5 !text-xs" disabled={!reason.trim() || change.isPending} onClick={() => change.mutate({ method: "post", url: `/subcontract-tasks/${task.id}/reopen`, body: { reason }, done: "subs.tasks.reopened" })}>
                        {t("subs.tasks.reopen")}
                      </Button>
                    </div>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {editable && (
        <div className="mt-2 flex flex-wrap gap-2">
          <input
            className="input min-w-0 flex-[2_1_12rem]"
            maxLength={255}
            value={title}
            placeholder={t("subs.tasks.placeholder")}
            aria-label={t("subs.tasks.new")}
            onChange={(e) => setTitle(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                add();
              }
            }}
          />
          <input className="input min-w-0 flex-[1_1_8rem]" type="date" value={due} onChange={(e) => setDue(e.target.value)} aria-label={t("subs.tasks.dueOptional")} />
          <Button variant="secondary" disabled={!title.trim() || change.isPending} onClick={add}>
            {t("subs.tasks.add")}
          </Button>
        </div>
      )}
    </div>
  );
}

export function WhatsAppButton({ phone, text, label, className = "" }) {
  const { t } = useTranslation();
  const number = waNumber(phone);
  if (!number) return <span className="text-xs text-zinc-400">{t("subs.noPhone")}</span>;
  return (
    <a href={whatsappUrl(phone, text)} target="_blank" rel="noreferrer" className={`btn btn-secondary !h-8 !px-2.5 !text-xs ${className}`}>
      <svg viewBox="0 0 24 24" className="h-3.5 w-3.5 text-emerald-600" fill="currentColor" aria-hidden="true">
        <path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2Zm0 18.2a8.2 8.2 0 0 1-4.2-1.1l-.3-.2-3 .8.8-2.9-.2-.3A8.2 8.2 0 1 1 12 20.2Zm4.5-6.1c-.2-.1-1.5-.7-1.7-.8-.2-.1-.4-.1-.6.1l-.8 1c-.1.2-.3.2-.5.1a6.7 6.7 0 0 1-3.3-2.9c-.3-.4.2-.4.7-1.3.1-.2 0-.3 0-.4l-.8-1.8c-.2-.5-.4-.4-.6-.4h-.5a1 1 0 0 0-.7.3 3 3 0 0 0-.9 2.2 5.2 5.2 0 0 0 1.1 2.7 11.8 11.8 0 0 0 4.5 4c1.7.7 2.3.8 3.2.6.5-.1 1.5-.6 1.7-1.2.2-.6.2-1.1.1-1.2l-.4-.2Z" />
      </svg>
      {label ?? t("subs.sendWhatsApp")}
    </a>
  );
}

// ---------- One job ----------

export function JobRow({ job, onOpen, showSub = true, showProject = true }) {
  const { t } = useTranslation();
  const meta = [showSub && job.supplier_name, showProject && job.deal_title, formatShortDate(job.start_date)].filter(Boolean);
  return (
    <li>
      <button type="button" onClick={() => onOpen(job)} className="flex w-full flex-col gap-1.5 px-5 py-3 text-left transition-colors duration-150 hover:bg-zinc-50">
        <span className="flex w-full items-start justify-between gap-3">
          <span className="min-w-0">
            <span className="block truncate text-sm font-medium text-zinc-900">{job.title}</span>
            <span className="block truncate text-xs text-zinc-500">{meta.join(" · ")}</span>
          </span>
          <JobStatus status={job.status} />
        </span>
        {(job.status === "accepted" || job.status === "completed") && <ProgressBar value={job.progress} className="w-full" />}
        {job.tasks_total > 0 && (
          <span className="text-xs text-zinc-500">
            {t("subs.tasks.count", { done: job.tasks_done, total: job.tasks_total })}
            {job.tasks_overdue > 0 && job.status === "accepted" && <span className="font-medium text-red-700"> · {t("subs.tasks.overdueCount", { count: job.tasks_overdue })}</span>}
          </span>
        )}
        {job.status === "declined" && job.decline_reason && <span className="text-xs text-red-700">{t("subs.job.declinedBecause", { reason: job.decline_reason })}</span>}
      </button>
    </li>
  );
}

const EVENT_TONE = {
  accepted: "bg-emerald-500",
  declined: "bg-red-500",
  progress: "bg-indigo-500",
  completed: "bg-amber-500",
  confirmed: "bg-emerald-600",
  reopened: "bg-amber-500",
  withdrawn: "bg-zinc-400",
  task_done: "bg-emerald-500",
  task_reopened: "bg-amber-500",
};

export function JobSheet({ jobId, onClose, canWrite }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { data: company } = useCompany();
  const team = useTeamMap();
  const { data: job } = useSubcontractJob(jobId);
  const [mode, setMode] = useState(null); // withdraw | reopen | note
  const [text, setText] = useState("");
  const [progress, setProgress] = useState("");
  useEffect(() => {
    setMode(null);
    setText("");
    setProgress("");
  }, [jobId]);
  const refresh = (data) => {
    queryClient.setQueryData(["subcontract-job", jobId], data);
    queryClient.invalidateQueries({ queryKey: ["subcontract-jobs"] });
    queryClient.invalidateQueries({ queryKey: ["subcontractors"] });
    queryClient.invalidateQueries({ queryKey: ["activities"] });
  };
  const act = useMutation({
    mutationFn: ({ action, body }) => apiClient.post(`/subcontract-jobs/${jobId}/${action}`, body ?? {}).then((r) => r.data),
    onSuccess: (data, { action }) => {
      if (action === "updates") {
        queryClient.invalidateQueries({ queryKey: ["subcontract-job", jobId] });
        queryClient.invalidateQueries({ queryKey: ["subcontract-jobs"] });
      } else refresh(data);
      const said = text.trim();
      setMode(null);
      setText("");
      setProgress("");
      // They're emailed; offer WhatsApp too, so they see it on site.
      const message = { reopen: "subs.wa.sentBack", updates: "subs.wa.note", withdraw: "subs.wa.withdrawn" }[action];
      toast.success(t(`subs.job.done.${action}`), {
        action: message && (action !== "updates" || said) ? offerWhatsApp(t, job, t(message, { job: job?.title ?? "", reason: said, link: job?.link_url ?? "" })) : undefined,
        duration: message ? 10000 : undefined,
      });
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  const run = (action, body) => act.mutate({ action, body });

  const footer = job && canWrite && (
    <>
      {mode ? (
        <>
          <Button variant="secondary" onClick={() => setMode(null)}>
            {t("common.cancel")}
          </Button>
          {mode === "withdraw" && (
            <Button variant="danger" disabled={act.isPending} onClick={() => run("withdraw", { reason: text || null })}>
              {t("subs.job.withdraw")}
            </Button>
          )}
          {mode === "reopen" && (
            <Button disabled={!text.trim() || act.isPending} onClick={() => run("reopen", { reason: text })}>
              {t("subs.job.sendBack")}
            </Button>
          )}
          {mode === "note" && (
            <Button disabled={(!text.trim() && progress === "") || act.isPending} onClick={() => run("updates", { note: text || null, progress: progress === "" ? null : Number(progress) })}>
              {t("common.save")}
            </Button>
          )}
        </>
      ) : (
        <>
          {["offered", "accepted"].includes(job.status) && (
            <Button variant="secondary" className="sm:mr-auto" onClick={() => setMode("withdraw")}>
              {t("subs.job.withdraw")}
            </Button>
          )}
          {job.status === "accepted" && (
            <Button variant="secondary" onClick={() => setMode("note")}>
              {t("subs.job.addNote")}
            </Button>
          )}
          {job.status === "offered" && job.link_url && (
            <WhatsAppButton phone={job.supplier_phone} className="!h-10 !text-sm" text={offerText(t, { job, company: company?.company_name, link: job.link_url })} />
          )}
          {job.status === "offered" && (
            <Button variant="secondary" disabled={act.isPending} onClick={() => run("resend")}>
              {t("subs.job.resend")}
            </Button>
          )}
          {job.status === "completed" && (
            <>
              <Button variant="secondary" onClick={() => setMode("reopen")}>
                {t("subs.job.sendBack")}
              </Button>
              <Button disabled={act.isPending} onClick={() => run("confirm")}>
                {t("subs.job.confirm")}
              </Button>
            </>
          )}
        </>
      )}
    </>
  );

  return (
    <Sheet open={Boolean(jobId)} onClose={onClose} title={job?.title ?? t("subs.job.loading")} footer={footer || undefined}>
      {!job ? (
        <div className="h-40 animate-pulse rounded-lg bg-zinc-50" />
      ) : (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-2">
            <JobStatus status={job.status} />
            {job.status === "completed" && <span className="text-xs text-amber-800">{t("subs.job.checkIt")}</span>}
          </div>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
            <div className="col-span-2 sm:col-span-1">
              <dt className="text-xs text-zinc-500">{t("subs.job.subcontractor")}</dt>
              <dd className="mt-0.5 font-medium text-zinc-900">
                <Link to={`/subcontractors/${job.supplier_id}`} className="hover:underline" onClick={onClose}>
                  {job.supplier_name}
                </Link>
              </dd>
            </div>
            <div className="col-span-2 sm:col-span-1">
              <dt className="text-xs text-zinc-500">{t("subs.job.project")}</dt>
              <dd className="mt-0.5 font-medium text-zinc-900">
                {job.deal_id ? (
                  <Link to={`/deals/${job.deal_id}`} className="hover:underline" onClick={onClose}>
                    {job.deal_title}
                  </Link>
                ) : (
                  "—"
                )}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-zinc-500">{t("subs.job.when")}</dt>
              <dd className="mt-0.5 font-medium text-zinc-900">
                {formatDate(job.start_date)}
                {job.end_date ? ` – ${formatDate(job.end_date)}` : ""}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-zinc-500">{t("subs.job.amount")}</dt>
              <dd className="mt-0.5 font-medium tabular-nums text-zinc-900">{job.amount != null ? formatMoney(job.amount) : "—"}</dd>
            </div>
            {job.site_address && (
              <div className="col-span-2">
                <dt className="text-xs text-zinc-500">{t("subs.job.site")}</dt>
                <dd className="mt-0.5 whitespace-pre-line text-zinc-900">{job.site_address}</dd>
              </div>
            )}
            {job.scope && (
              <div className="col-span-2">
                <dt className="text-xs text-zinc-500">{t("subs.job.scope")}</dt>
                <dd className="mt-0.5 whitespace-pre-line text-zinc-700">{job.scope}</dd>
              </div>
            )}
          </dl>
          {["accepted", "completed", "confirmed"].includes(job.status) && (
            <div>
              <p className="mb-1 text-xs text-zinc-500">{t(job.tasks_total ? "subs.tasks.progressFromTasks" : "subs.progress")}</p>
              <ProgressBar value={job.progress} />
            </div>
          )}
          <JobTasks job={job} canWrite={canWrite} onChanged={refresh} />

          {mode === "withdraw" && (
            <Field label={t("subs.job.withdrawReason")} hint={t("subs.job.withdrawHint")}>
              <textarea className="input" rows={2} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
            </Field>
          )}
          {mode === "reopen" && (
            <Field label={t("subs.job.sendBackReason")} hint={t("subs.job.sendBackHint")}>
              <textarea className="input" rows={2} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} autoFocus />
            </Field>
          )}
          {mode === "note" && (
            <div className="space-y-3">
              <Field label={t("subs.job.noteLabel")}>
                <textarea className="input" rows={2} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} autoFocus />
              </Field>
              {!job.tasks_total && (
                <Field label={t("subs.job.progressLabel")}>
                  <input className="input" type="number" min="0" max="100" inputMode="numeric" value={progress} onChange={(e) => setProgress(e.target.value)} placeholder={String(job.progress)} />
                </Field>
              )}
            </div>
          )}

          <div>
            <h3 className="mb-2 text-sm font-semibold text-zinc-900">{t("subs.job.history")}</h3>
            {job.updates.length === 0 ? (
              <p className="text-sm text-zinc-500">{t(job.status === "offered" ? "subs.job.waiting" : "subs.job.noUpdates")}</p>
            ) : (
              <ol className="space-y-4">
                {job.updates.map((u) => (
                  <li key={u.id} className="flex gap-3">
                    <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${EVENT_TONE[u.event] ?? "bg-zinc-400"}`} aria-hidden="true" />
                    <div className="min-w-0 flex-1">
                      <p className="text-sm text-zinc-900">
                        <span className="font-medium">{u.author_id ? team.get(u.author_id)?.full_name ?? t("subs.job.yourTeam") : job.supplier_name}</span>{" "}
                        {t(`subs.event.${u.event}`, { task: u.task_title ?? "" })}
                        {u.event === "progress" && u.progress != null ? ` · ${u.progress}%` : ""}
                      </p>
                      <p className="text-xs text-zinc-500">{formatDateTime(u.created_at, WHEN)}</p>
                      {u.note && <p className="mt-1 whitespace-pre-line text-sm text-zinc-700">{u.note}</p>}
                      {u.photo_ids.length > 0 && (
                        <div className="mt-2 grid grid-cols-3 gap-2 sm:grid-cols-4">
                          {u.photo_ids.map((id) => (
                            <AuthImage key={id} src={`/subcontract-photos/${id}`} alt={t("subs.photo")} className="aspect-square w-full rounded-md object-cover ring-1 ring-zinc-200" />
                          ))}
                        </div>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </div>
      )}
    </Sheet>
  );
}

// ---------- On a deal: the project's subcontracted work ----------

export function DealSubcontracts({ deal, canWrite, Card }) {
  const { t } = useTranslation();
  const { data: jobs = [] } = useSubcontractJobs({ deal_id: deal.id });
  const [offering, setOffering] = useState(false);
  const [openJob, setOpenJob] = useState(null);
  const live = jobs.filter((j) => j.status !== "withdrawn");
  const committed = live.filter((j) => ["accepted", "completed", "confirmed"].includes(j.status)).reduce((sum, j) => sum + Number(j.amount ?? 0), 0);
  return (
    <>
      <Card
        title={t("subs.onDeal.title")}
        action={
          canWrite && (
            <button type="button" onClick={() => setOffering(true)} className="text-xs font-medium text-zinc-500 hover:text-zinc-900">
              {t("subs.offer.short")}
            </button>
          )
        }
      >
        {live.length ? (
          <>
            <ul className="divide-y divide-zinc-100">
              {live.map((job) => (
                <JobRow key={job.id} job={job} onOpen={(j) => setOpenJob(j.id)} showProject={false} />
              ))}
            </ul>
            {committed > 0 && (
              <p className="flex justify-between border-t border-zinc-100 px-5 py-2.5 text-xs text-zinc-500">
                <span>{t("subs.onDeal.committed")}</span>
                <span className="font-medium tabular-nums text-zinc-800">{formatMoney(committed)}</span>
              </p>
            )}
          </>
        ) : (
          <p className="px-5 py-4 text-sm text-zinc-500">{t("subs.onDeal.none")}</p>
        )}
      </Card>
      <OfferJobSheet open={offering} onClose={() => setOffering(false)} dealId={deal.id} />
      <JobSheet jobId={openJob} onClose={() => setOpenJob(null)} canWrite={canWrite} />
    </>
  );
}

