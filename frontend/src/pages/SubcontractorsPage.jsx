import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";
import apiClient from "../services/apiClient";
import { useAuth } from "../context/AuthContext";
import { useCompany, useSubcontractJobs, useSubcontractor, useSubcontractors, useSubcontractorTrades } from "../hooks/useApi";
import { PlanNotice, useHasFeature } from "../components/Billing";
import { BackLink } from "../components/DocumentView";
import {
  ComplianceBadge,
  DocumentRow,
  DocumentSheet,
  EMPTY_SUB,
  JobRow,
  JobSheet,
  linkText,
  OfferJobSheet,
  SubcontractorSheet,
  WhatsAppButton,
} from "../components/subcontractors";
import { Avatar, Button, EmptyState, ErrorState, FilterChips, ListSkeleton, PageHeader, PlusIcon, StatusBadge } from "../components/ui";
import { errorMessage } from "../utils/format";

const JOB_FILTERS = ["open", "completed", "offered", "confirmed", "all"];

function Tabs({ tab, onChange, counts }) {
  const { t } = useTranslation();
  return (
    <div className="mb-4 flex gap-1 border-b border-zinc-200" role="tablist">
      {["list", "jobs"].map((key) => (
        <button
          key={key}
          type="button"
          role="tab"
          aria-selected={tab === key}
          onClick={() => onChange(key)}
          className={`-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-medium transition-colors duration-150 ${
            tab === key ? "border-indigo-600 text-zinc-900" : "border-transparent text-zinc-500 hover:text-zinc-800"
          }`}
        >
          {t(`subs.tabs.${key}`)}
          {key === "jobs" && counts > 0 && (
            <span className="rounded-full bg-amber-100 px-1.5 text-[11px] font-semibold tabular-nums text-amber-800" title={t("subs.toConfirm", { count: counts })}>
              {counts}
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

/** The company's subcontractor network and the work offered to it (Scale plan). */
export default function SubcontractorsPage() {
  const { t } = useTranslation();
  const { user } = useAuth();
  const included = useHasFeature("subcontractors");
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "jobs" ? "jobs" : "list";
  const jobId = params.get("job");
  const canWrite = user?.role !== "viewer";
  const [adding, setAdding] = useState(params.get("add") === "1");
  const [offering, setOffering] = useState(false);
  const { data: toConfirm = [] } = useSubcontractJobs({ status: "completed" }, { enabled: included === true });
  const setParam = (changes) => {
    const next = new URLSearchParams(params);
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    setParams(next, { replace: true });
  };

  if (included === false) {
    return (
      <>
        <PageHeader title={t("nav.subcontractors")} subtitle={t("subs.subtitle")} />
        <PlanNotice feature="subcontractors" />
      </>
    );
  }

  return (
    <>
      <PageHeader
        title={t("nav.subcontractors")}
        subtitle={t("subs.subtitle")}
        actions={
          canWrite && (
            <>
              <Button variant="secondary" onClick={() => setAdding(true)}>
                <PlusIcon className="h-4 w-4" /> {t("subs.add")}
              </Button>
              <Button onClick={() => setOffering(true)}>{t("subs.offer.title")}</Button>
            </>
          )
        }
      />
      <Tabs tab={tab} onChange={(key) => setParam({ tab: key === "jobs" ? "jobs" : null })} counts={toConfirm.length} />
      {tab === "list" ? <SubcontractorList /> : <JobList onOpen={(job) => setParam({ job: job.id })} />}
      <SubcontractorSheet
        sub={adding ? EMPTY_SUB : null}
        onClose={() => {
          setAdding(false);
          if (params.get("add")) setParam({ add: null });
        }}
      />
      <OfferJobSheet open={offering} onClose={() => setOffering(false)} />
      <JobSheet jobId={jobId} onClose={() => setParam({ job: null })} canWrite={canWrite} />
    </>
  );
}

function SubcontractorList() {
  const { t } = useTranslation();
  const [search, setSearch] = useState("");
  const [trade, setTrade] = useState("");
  const [showInactive, setShowInactive] = useState(false);
  const { data: trades = [] } = useSubcontractorTrades();
  const { data, isLoading, isError, refetch } = useSubcontractors({
    ...(search.trim() && { search: search.trim() }),
    ...(trade && { trade }),
    include_inactive: showInactive,
  });
  return (
    <>
      <div className="mb-3 flex flex-col gap-2 sm:flex-row sm:items-center">
        <input className="input sm:max-w-xs" type="search" placeholder={t("subs.search")} aria-label={t("subs.search")} value={search} onChange={(e) => setSearch(e.target.value)} />
        <label className="flex items-center gap-2 text-sm text-zinc-600">
          <input type="checkbox" className="h-4 w-4" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
          {t("subs.showInactive")}
        </label>
      </div>
      {trades.length > 1 && (
        <FilterChips
          label={t("subs.trade")}
          value={trade}
          onChange={setTrade}
          options={[{ value: "", label: t("subs.allTrades") }, ...trades.map((x) => ({ value: x, label: x }))]}
        />
      )}
      {isLoading ? (
        <ListSkeleton />
      ) : isError ? (
        <ErrorState onRetry={refetch} />
      ) : data.length === 0 ? (
        <EmptyState title={t(search || trade ? "subs.noneFound" : "subs.none")} description={search || trade ? undefined : t("subs.noneHint")} />
      ) : (
        <ul className="card divide-y divide-zinc-100">
          {data.map((s) => (
            <li key={s.id}>
              <Link to={`/subcontractors/${s.id}`} className="flex w-full items-center gap-3 px-4 py-3.5 transition-colors duration-150 hover:bg-zinc-50">
                <Avatar name={s.name} />
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium text-zinc-900">{s.name}</p>
                  <p className="truncate text-[13px] text-zinc-500">{[s.trade, s.areas, s.phone].filter(Boolean).join(" · ") || t("subs.noDetails")}</p>
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1 sm:flex-row sm:items-center sm:gap-2">
                  <ComplianceBadge sub={s} />
                  {s.open_jobs > 0 && <span className="text-xs tabular-nums text-zinc-500">{t("subs.openJobs", { count: s.open_jobs })}</span>}
                  {!s.is_active && <StatusBadge status="inactive" />}
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function JobList({ onOpen }) {
  const { t } = useTranslation();
  const [filter, setFilter] = useState("open");
  const params = filter === "open" ? { open: true } : filter === "all" ? {} : { status: filter };
  const { data, isLoading, isError, refetch } = useSubcontractJobs(params);
  return (
    <>
      <FilterChips label={t("subs.jobFilter")} value={filter} onChange={setFilter} options={JOB_FILTERS.map((value) => ({ value, label: t(`subs.filters.${value}`) }))} />
      {isLoading ? (
        <ListSkeleton />
      ) : isError ? (
        <ErrorState onRetry={refetch} />
      ) : data.length === 0 ? (
        <EmptyState title={t("subs.noJobs")} description={filter === "open" ? t("subs.noJobsHint") : undefined} />
      ) : (
        <ul className="card divide-y divide-zinc-100">
          {data.map((job) => (
            <JobRow key={job.id} job={job} onOpen={onOpen} />
          ))}
        </ul>
      )}
    </>
  );
}

function Card({ title, action, children, padded = false }) {
  return (
    <section className="card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-100 px-5 py-3.5">
        <h2 className="text-sm font-semibold text-zinc-900">{title}</h2>
        {action}
      </div>
      <div className={padded ? "p-5" : ""}>{children}</div>
    </section>
  );
}

export function SubcontractorDetailPage() {
  const { id } = useParams();
  const { t } = useTranslation();
  const { user } = useAuth();
  const canWrite = user?.role !== "viewer";
  const queryClient = useQueryClient();
  const { data: company } = useCompany();
  const { data: sub, isLoading, isError, refetch } = useSubcontractor(id);
  const { data: jobs = [] } = useSubcontractJobs({ supplier_id: id });
  // A snapshot, so a background refresh doesn't reset the form being typed in.
  const [editing, setEditing] = useState(null);
  const [addingDoc, setAddingDoc] = useState(false);
  const [offering, setOffering] = useState(false);
  const [openJob, setOpenJob] = useState(null);
  const link = useMutation({
    mutationFn: (action) => (action === "off" ? apiClient.delete(`/subcontractors/${id}/link`) : apiClient.post(`/subcontractors/${id}/link`)).then((r) => r.data),
    onSuccess: (data, action) => {
      queryClient.setQueryData(["subcontractor", id], data);
      queryClient.invalidateQueries({ queryKey: ["subcontract-jobs"] });
      toast.success(t(action === "off" ? "subs.link.turnedOff" : "subs.link.renewed"));
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  const toggleActive = useMutation({
    mutationFn: () => apiClient.patch(`/subcontractors/${id}`, { is_active: !sub.is_active }).then((r) => r.data),
    onSuccess: (data) => {
      queryClient.setQueryData(["subcontractor", id], data);
      queryClient.invalidateQueries({ queryKey: ["subcontractors"] });
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  if (isLoading) return <ListSkeleton />;
  if (isError) return <ErrorState onRetry={refetch} />;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(sub.link_url);
      toast.success(t("subs.link.copied"));
    } catch {
      toast.error(t("subs.link.copyFailed"));
    }
  };

  return (
    <div>
      <div className="mb-3">
        <BackLink to="/subcontractors">{t("nav.subcontractors")}</BackLink>
      </div>
      <PageHeader
        title={sub.name}
        subtitle={[sub.trade, sub.areas].filter(Boolean).join(" · ") || undefined}
        eyebrow={!sub.is_active ? <StatusBadge status="inactive" /> : undefined}
        actions={
          canWrite && (
            <>
              <Button variant="secondary" onClick={() => setEditing(sub)}>
                {t("common.edit")}
              </Button>
              {sub.is_active && <Button onClick={() => setOffering(true)}>{t("subs.offer.title")}</Button>}
            </>
          )
        }
      />
      <div className="grid items-start gap-6 lg:grid-cols-12">
        <aside className="min-w-0 space-y-6 lg:col-span-4">
          <Card title={t("subs.details")} padded>
            <dl className="space-y-3 text-sm">
              {[
                ["contact_name", sub.contact_name],
                ["phone", sub.phone && <a href={`tel:${sub.phone}`} className="hover:underline">{sub.phone}</a>],
                ["email", sub.email && <a href={`mailto:${sub.email}`} className="break-all hover:underline">{sub.email}</a>],
                ["rates", sub.rates && <span className="whitespace-pre-line">{sub.rates}</span>],
                ["tax_number", sub.tax_number],
                ["notes", sub.notes && <span className="whitespace-pre-line">{sub.notes}</span>],
              ]
                .filter(([, value]) => value)
                .map(([key, value]) => (
                  <div key={key}>
                    <dt className="text-xs text-zinc-500">{t(`subs.fields.${key}`)}</dt>
                    <dd className="mt-0.5 font-medium text-zinc-900">{value}</dd>
                  </div>
                ))}
            </dl>
            {canWrite && (
              <Button variant="secondary" className="mt-4 !h-8 !px-2.5 !text-xs" disabled={toggleActive.isPending} onClick={() => toggleActive.mutate()}>
                {t(sub.is_active ? "subs.deactivate" : "subs.reactivate")}
              </Button>
            )}
          </Card>
          <Card title={t("subs.link.title")} padded>
            {sub.is_active && !sub.email && (
              <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">{t("subs.link.noEmail")}</p>
            )}
            {sub.is_active && !sub.portal_enabled ? (
              <>
                <p className="text-sm text-zinc-600">{t("subs.link.stopped")}</p>
                {canWrite && (
                  <Button variant="secondary" className="mt-3 !h-8 !px-2.5 !text-xs" disabled={link.isPending} onClick={() => link.mutate("renew")}>
                    {t("subs.link.allow")}
                  </Button>
                )}
              </>
            ) : sub.link_url ? (
              <>
                <p className="text-sm text-zinc-600">{t("subs.link.body")}</p>
                <p className="mt-3 truncate rounded-md bg-zinc-50 px-3 py-2 font-mono text-xs text-zinc-600 ring-1 ring-zinc-200" title={sub.link_url}>
                  {sub.link_url}
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button variant="secondary" className="!h-8 !px-2.5 !text-xs" onClick={copy}>
                    {t("subs.link.copy")}
                  </Button>
                  <WhatsAppButton phone={sub.phone} text={linkText(t, { name: sub.contact_name || sub.name, company: company?.company_name, link: sub.link_url })} />
                </div>
                {canWrite && (
                  <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 border-t border-zinc-100 pt-3">
                    <button type="button" className="text-xs font-medium text-zinc-500 hover:text-zinc-900" disabled={link.isPending} onClick={() => window.confirm(t("subs.link.renewConfirm")) && link.mutate("renew")}>
                      {t("subs.link.renew")}
                    </button>
                    <button type="button" className="text-xs font-medium text-red-600 hover:text-red-800" disabled={link.isPending} onClick={() => window.confirm(t("subs.link.offConfirm")) && link.mutate("off")}>
                      {t("subs.link.turnOff")}
                    </button>
                  </div>
                )}
              </>
            ) : (
              <>
                <p className="text-sm text-zinc-600">{t(sub.is_active ? "subs.link.none" : "subs.link.inactive")}</p>
                {canWrite && sub.is_active && (
                  <Button variant="secondary" className="mt-3 !h-8 !px-2.5 !text-xs" disabled={link.isPending} onClick={() => link.mutate("renew")}>
                    {t("subs.link.create")}
                  </Button>
                )}
              </>
            )}
          </Card>
        </aside>
        <div className="min-w-0 space-y-6 lg:col-span-8">
          <Card
            title={t("subs.docs.title")}
            action={
              canWrite && (
                <button type="button" onClick={() => setAddingDoc(true)} className="text-xs font-medium text-zinc-500 hover:text-zinc-900">
                  {t("subs.docs.add")}
                </button>
              )
            }
          >
            {sub.documents.length ? (
              <ul className="divide-y divide-zinc-100">
                {sub.documents.map((doc) => (
                  <DocumentRow key={doc.id} doc={doc} canWrite={canWrite} subId={id} />
                ))}
              </ul>
            ) : (
              <p className="px-5 py-4 text-sm text-zinc-500">{t("subs.docs.none")}</p>
            )}
          </Card>
          <Card title={t("subs.tabs.jobs")}>
            {jobs.length ? (
              <ul className="divide-y divide-zinc-100">
                {jobs.map((job) => (
                  <JobRow key={job.id} job={job} onOpen={(j) => setOpenJob(j.id)} showSub={false} />
                ))}
              </ul>
            ) : (
              <p className="px-5 py-4 text-sm text-zinc-500">{t("subs.noJobsFor")}</p>
            )}
          </Card>
        </div>
      </div>
      <SubcontractorSheet sub={editing} onClose={() => setEditing(null)} />
      <DocumentSheet subId={id} open={addingDoc} onClose={() => setAddingDoc(false)} />
      <OfferJobSheet open={offering} onClose={() => setOffering(false)} presetSubIds={[id]} />
      <JobSheet jobId={openJob} onClose={() => setOpenJob(null)} canWrite={canWrite} />
    </div>
  );
}
