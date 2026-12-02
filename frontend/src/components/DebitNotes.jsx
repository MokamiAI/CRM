import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";
import apiClient from "../services/apiClient";
import Sheet from "./Sheet";
import { DocumentViewer } from "./Documents";
import { computeTotals } from "./DocumentEditor";
import { Button, Field } from "./ui";
import { useCompany, useProducts } from "../hooks/useApi";
import { errorMessage, formatDate, formatMoney, todayISO } from "../utils/format";

// Sent to the customer: a debit note can add to it (a draft is edited instead).
export const DEBITABLE = ["sent", "partially_paid", "overdue", "paid"];

export function useDebitNotes(invoiceId) {
  return useQuery({
    queryKey: ["debit-notes", invoiceId],
    queryFn: () => apiClient.get(`/invoices/${invoiceId}/debit-notes`).then((r) => r.data),
    enabled: Boolean(invoiceId),
  });
}

let nextKey = 1;
const blankLine = (vat) => ({ key: nextKey++, product_id: null, description: "", quantity: "1", unit_price: "", tax_rate: vat });
const addDays = (iso, days) => {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + days);
  return d.toLocaleDateString("en-CA");
};

/** Add to an invoice that has gone out, even after it's been paid: extra
 *  lines on their own numbered debit note. The invoice keeps its total. */
export function DebitNoteSheet({ open, onClose, invoice, customerEmail, onIssued }) {
  const { t } = useTranslation();
  const { data: company } = useCompany();
  const { data: products = [] } = useProducts({ is_active: true });
  const vat = company && !company.vat_registered ? "0" : "15";
  const today = todayISO();
  const overdue = invoice.due_date < today;
  const [lines, setLines] = useState(() => [blankLine(vat)]);
  const [reason, setReason] = useState("");
  const [due, setDue] = useState("");
  const [notify, setNotify] = useState(true);

  const [lastOpen, setLastOpen] = useState(false);
  if (open !== lastOpen) {
    setLastOpen(open);
    if (open) {
      setLines([blankLine(vat)]);
      setReason("");
      setDue(addDays(today, company?.payment_terms_days ?? 30));
    }
  }

  const update = (key, patch) => setLines((prev) => prev.map((line) => (line.key === key ? { ...line, ...patch } : line)));
  // Typing (or picking) a product fills in its price and VAT.
  const describe = (key, description) => {
    const product = products.find((p) => p.name.toLowerCase() === description.trim().toLowerCase());
    update(key, product ? { description: product.name, product_id: product.id, unit_price: String(Number(product.unit_price)), tax_rate: String(Number(product.tax_rate)) } : { description, product_id: null });
  };

  const filled = lines.filter((line) => line.description.trim() || line.unit_price);
  const totals = computeTotals(filled);
  const linesOk = filled.length > 0 && filled.every((line) => line.description.trim() && Number(line.unit_price) > 0 && Number(line.quantity) > 0);
  const dueOk = !overdue || (due && due >= today);
  const valid = linesOk && dueOk && reason.trim().length >= 2;
  const owedNow = Number(invoice.amount_due) - Number(invoice.refund_due);
  const after = Math.round((owedNow + totals.total) * 100) / 100;

  const issue = useMutation({
    mutationFn: () =>
      apiClient
        .post(
          `/invoices/${invoice.id}/debit-notes`,
          {
            items: filled.map((line) => ({
              product_id: line.product_id,
              description: line.description.trim(),
              quantity: line.quantity,
              unit_price: Number(line.unit_price).toFixed(2),
              tax_rate: line.tax_rate || "0",
            })),
            reason,
            ...(overdue ? { due_date: due } : {}),
          },
          { params: { notify: notify && Boolean(customerEmail) } }
        )
        .then((r) => r.data),
    onSuccess: (note) => {
      onIssued();
      onClose();
      toast.success(t("debit.issued", { number: note.debit_note_number, amount: formatMoney(note.total) }), {
        description: notify && customerEmail ? t("invoice.emailing", { email: customerEmail }) : undefined,
      });
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={t("debit.title", { number: invoice.invoice_number })}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <button type="submit" form="debit-form" className="btn btn-primary" disabled={!valid || issue.isPending}>
            {issue.isPending ? t("common.saving") : t("debit.issue")}
          </button>
        </>
      }
    >
      <form
        id="debit-form"
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid) issue.mutate();
        }}
      >
        <p className="text-sm text-zinc-600">{t("debit.body")}</p>

        <datalist id="debit-products">
          {products.map((p) => (
            <option key={p.id} value={p.name} />
          ))}
        </datalist>
        <ul className="space-y-3">
          {lines.map((line, n) => (
            <li key={line.key} className="rounded-lg p-3 ring-1 ring-inset ring-zinc-200">
              <div className="flex items-start gap-2">
                <label className="min-w-0 flex-1">
                  <span className="label">{t("debit.what", { n: n + 1 })}</span>
                  <input
                    className="input"
                    list="debit-products"
                    maxLength={500}
                    placeholder={t("debit.whatPlaceholder")}
                    value={line.description}
                    onChange={(e) => describe(line.key, e.target.value)}
                    data-testid="debit-description"
                  />
                </label>
                {lines.length > 1 && (
                  <button
                    type="button"
                    aria-label={t("debit.removeLine", { n: n + 1 })}
                    onClick={() => setLines((prev) => prev.filter((l) => l.key !== line.key))}
                    className="mt-6 flex h-9 w-9 shrink-0 items-center justify-center rounded-md text-zinc-400 hover:bg-zinc-100 hover:text-red-600"
                  >
                    ×
                  </button>
                )}
              </div>
              <div className="mt-2 grid grid-cols-3 gap-2">
                <label>
                  <span className="label">{t("editor.qty")}</span>
                  <input className="input tabular-nums" inputMode="decimal" value={line.quantity} onChange={(e) => update(line.key, { quantity: e.target.value })} data-testid="debit-qty" />
                </label>
                <label>
                  <span className="label">{t("debit.price")}</span>
                  <input className="input tabular-nums" inputMode="decimal" placeholder="0.00" value={line.unit_price} onChange={(e) => update(line.key, { unit_price: e.target.value })} data-testid="debit-price" />
                </label>
                <label>
                  <span className="label">{t("debit.vat")}</span>
                  <input className="input tabular-nums" inputMode="decimal" value={line.tax_rate} onChange={(e) => update(line.key, { tax_rate: e.target.value })} data-testid="debit-vat" />
                </label>
              </div>
            </li>
          ))}
        </ul>
        <button type="button" className="text-sm font-medium text-indigo-600 hover:text-indigo-700" onClick={() => setLines((prev) => [...prev, blankLine(vat)])}>
          + {t("debit.addLine")}
        </button>

        <Field label={t("debit.reason")} hint={t("debit.reasonHint")}>
          <textarea className="input min-h-[76px]" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="debit-reason" />
        </Field>

        {overdue && (
          <Field label={t("debit.dueBy")} hint={t("debit.dueByHint", { date: formatDate(invoice.due_date) })} error={dueOk ? null : t("debit.duePast")}>
            <input type="date" className="input" min={today} value={due} onChange={(e) => setDue(e.target.value)} data-testid="debit-due" />
          </Field>
        )}

        {totals.total > 0 && (
          <dl className="space-y-1.5 rounded-lg bg-zinc-50 p-3 text-sm ring-1 ring-inset ring-zinc-200">
            <div className="flex justify-between gap-4">
              <dt className="text-zinc-500">{t("debit.thisNote")}</dt>
              <dd className="tabular-nums">
                + {formatMoney(totals.total)}
                {totals.tax > 0 && <span className="text-zinc-400"> ({t("debit.inclVat", { amount: formatMoney(totals.tax) })})</span>}
              </dd>
            </div>
            <div className="flex justify-between gap-4">
              <dt className="text-zinc-500">{t("debit.owedNow")}</dt>
              <dd className="tabular-nums">{formatMoney(owedNow)}</dd>
            </div>
            <div className="flex justify-between gap-4 border-t border-zinc-200 pt-1.5 font-semibold text-zinc-900">
              <dt>{after < 0 ? t("credit.refundDue") : t("invoice.balanceDue")}</dt>
              <dd className="tabular-nums">{formatMoney(Math.abs(after))}</dd>
            </div>
          </dl>
        )}

        <label className="flex items-center gap-3 text-sm">
          <input
            type="checkbox"
            className="h-4 w-4"
            checked={notify && Boolean(customerEmail)}
            disabled={!customerEmail}
            onChange={(e) => setNotify(e.target.checked)}
          />
          <span className="text-zinc-700">{customerEmail ? t("debit.email", { email: customerEmail }) : t("invoice.noEmail")}</span>
        </label>
      </form>
    </Sheet>
  );
}

/** The invoice's debit notes: view or print, email again, void a mistake. */
export function DebitNotesCard({ notes, canVoid, canSend, customerName, onChanged }) {
  const { t } = useTranslation();
  const [viewing, setViewing] = useState(null);
  const [voiding, setVoiding] = useState(null);

  const send = useMutation({
    mutationFn: (note) => apiClient.post(`/debit-notes/${note.id}/send`).then((r) => r.data),
    onSuccess: (note) => toast.success(t("debit.sent", { number: note.debit_note_number })),
    onError: (error) => toast.error(errorMessage(error)),
  });
  const voidNote = useMutation({
    mutationFn: (note) => apiClient.post(`/debit-notes/${note.id}/void`).then((r) => r.data),
    onSuccess: (note) => {
      setVoiding(null);
      onChanged();
      toast.success(t("debit.voided", { number: note.debit_note_number }));
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  if (!notes.length) return null;
  return (
    <section className="card overflow-hidden" data-testid="debit-notes">
      <h2 className="border-b border-zinc-100 px-5 py-3.5 text-sm font-semibold text-zinc-900">{t("debit.debitNotes")}</h2>
      <ul className="divide-y divide-zinc-100">
        {notes.map((note) => {
          const isVoid = note.status === "void";
          return (
            <li key={note.id} className="space-y-2 px-5 py-3 text-sm">
              <div className="flex items-baseline justify-between gap-3">
                <p className={`font-medium ${isVoid ? "text-zinc-400 line-through" : "text-zinc-900"}`}>
                  {note.debit_note_number}
                  {isVoid && <span className="ml-2 text-xs font-normal no-underline">{t("status.void")}</span>}
                </p>
                <p className={`shrink-0 font-medium tabular-nums ${isVoid ? "text-zinc-400 line-through" : "text-zinc-900"}`}>+ {formatMoney(note.total)}</p>
              </div>
              <p className="break-words text-zinc-500">
                {formatDate(note.issue_date)} · {note.reason}
              </p>
              <ul className="space-y-0.5 text-xs text-zinc-500">
                {note.items.map((item) => (
                  <li key={item.id} className="flex justify-between gap-3">
                    <span className="min-w-0 break-words">
                      {Number(item.quantity) !== 1 && `${Number(item.quantity)} × `}
                      {item.description}
                    </span>
                    <span className="shrink-0 tabular-nums">{formatMoney(item.line_total)}</span>
                  </li>
                ))}
              </ul>
              <div className="flex flex-wrap gap-x-3 gap-y-1">
                <button type="button" className="font-medium text-indigo-600 hover:text-indigo-700" onClick={() => setViewing(note)}>
                  {t("documents.view")}
                </button>
                {!isVoid && canSend && (
                  <button type="button" className="font-medium text-indigo-600 hover:text-indigo-700 disabled:opacity-50" disabled={send.isPending} onClick={() => send.mutate(note)}>
                    {t("credit.emailAgain")}
                  </button>
                )}
                {!isVoid && canVoid && (
                  <button type="button" className="font-medium text-zinc-500 hover:text-red-600" onClick={() => setVoiding(note)}>
                    {t("invoice.void")}
                  </button>
                )}
              </div>
            </li>
          );
        })}
      </ul>

      <DocumentViewer
        open={Boolean(viewing)}
        onClose={() => setViewing(null)}
        url={viewing ? `/debit-notes/${viewing.id}/document` : null}
        title={viewing ? `${viewing.debit_note_number} · ${customerName ?? ""}` : ""}
      />

      <Sheet
        open={Boolean(voiding)}
        onClose={() => setVoiding(null)}
        title={t("debit.voidTitle", { number: voiding?.debit_note_number ?? "" })}
        footer={
          <>
            <Button variant="secondary" onClick={() => setVoiding(null)}>
              {t("invoice.keep")}
            </Button>
            <Button variant="danger" disabled={voidNote.isPending} onClick={() => voidNote.mutate(voiding)}>
              {t("debit.voidConfirm")}
            </Button>
          </>
        }
      >
        <p className="text-sm text-zinc-600">{t("debit.voidBody", { amount: formatMoney(voiding?.total ?? 0) })}</p>
      </Sheet>
    </section>
  );
}
