"use client";

import { motion } from "framer-motion";
import { useState } from "react";
import {
  AlertTriangle,
  Calendar,
  Check,
  Edit3,
  Mail,
  ShieldAlert,
  Table2,
  X,
} from "lucide-react";
import type { DemoProposal } from "@/lib/demo-data";

export interface ProposalEditPayload {
  subject?: string;
  body?: string;
  afterValue?: string;
}

interface ApprovalCardProps {
  proposal: DemoProposal;
  onApprove: (id: string) => void;
  onReject: (id: string) => void;
  onEdit: (id: string, changes: ProposalEditPayload) => void;
  killSwitchOn?: boolean;
}

function riskLabel(risk: DemoProposal["risk"]): string {
  if (risk === "high") return "High risk";
  if (risk === "medium") return "Medium risk";
  return "Low risk";
}

function riskColor(risk: DemoProposal["risk"]): string {
  if (risk === "high") return "text-[var(--blocked)] border-[var(--blocked)]";
  if (risk === "medium") return "text-[var(--warn)] border-[var(--warn)]";
  return "text-[var(--safe)] border-[var(--safe)]";
}

function statusBadge(status: DemoProposal["status"]): { text: string; cls: string } {
  switch (status) {
    case "approved":
      return { text: "Approved", cls: "text-[var(--safe)] border-[var(--safe)]" };
    case "rejected":
      return { text: "Rejected", cls: "text-[var(--text-muted)] border-[var(--border)]" };
    case "blocked":
      return { text: "Blocked", cls: "text-[var(--blocked)] border-[var(--blocked)]" };
    default:
      return { text: "Needs approval", cls: "text-[var(--warn)] border-[var(--warn)]" };
  }
}

export function ApprovalCard({
  proposal,
  onApprove,
  onReject,
  onEdit,
  killSwitchOn = false,
}: ApprovalCardProps) {
  const [editing, setEditing] = useState(false);
  const [draftSubject, setDraftSubject] = useState(proposal.email?.subject ?? "");
  const [draftBody, setDraftBody] = useState(proposal.email?.body ?? "");
  const [draftAfter, setDraftAfter] = useState(proposal.sheetDiff?.rows[0]?.after ?? "");

  const badge = statusBadge(proposal.status);
  const isActionable = proposal.status === "pending";

  function handleSave() {
    onEdit(proposal.id, {
      subject: proposal.email ? draftSubject : undefined,
      body: proposal.email ? draftBody : undefined,
      afterValue: proposal.sheetDiff ? draftAfter : undefined,
    });
    setEditing(false);
  }

  return (
    <motion.article
      layout
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18 }}
      className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-4 shadow-sm"
      aria-label={proposal.title}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          {proposal.actionType === "create_event" ? (
            <Calendar className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
          ) : proposal.actionType === "update_cells" ? (
            <Table2 className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
          ) : (
            <Mail className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
          )}
          <h3 className="text-base font-semibold text-[var(--text)]">{proposal.title}</h3>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <span
            className={`rounded-full border px-2 py-0.5 text-xs font-semibold ${riskColor(proposal.risk)}`}
          >
            {riskLabel(proposal.risk)}
          </span>
          <span className={`rounded-full border px-2 py-0.5 text-xs font-semibold ${badge.cls}`}>
            {badge.text}
          </span>
        </div>
      </div>

      {proposal.tainted && (
        <div
          role="alert"
          className="mt-3 rounded-xl border border-[var(--blocked)] bg-[var(--surface-elevated)] p-3 text-xs text-[var(--blocked)]"
        >
          <p className="flex items-center gap-1.5 font-semibold">
            <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
            Taint warning — influenced by external content
          </p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-[var(--text)]">
            {proposal.taintReasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>
      )}

      {proposal.email && (
        <div className="mt-3 rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] p-3 text-sm">
          <div className="mb-2 flex flex-wrap items-center gap-1.5">
            <span className="text-xs font-medium text-[var(--text-muted)]">To:</span>
            {proposal.email.to.map((addr) => (
              <span
                key={addr}
                className="rounded-md border border-[var(--warn)] px-1.5 py-0.5 font-mono text-xs text-[var(--text)]"
              >
                {addr}
              </span>
            ))}
          </div>
          {editing ? (
            <div className="space-y-2">
              <label className="block text-xs text-[var(--text-muted)]">
                Subject
                <input
                  aria-label="Subject"
                  value={draftSubject}
                  onChange={(e) => setDraftSubject(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-sm text-[var(--text)]"
                />
              </label>
              <label className="block text-xs text-[var(--text-muted)]">
                Body (plain text)
                <textarea
                  aria-label="Body"
                  rows={4}
                  value={draftBody}
                  onChange={(e) => setDraftBody(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-sm text-[var(--text)]"
                />
              </label>
            </div>
          ) : (
            <>
              <p className="font-medium text-[var(--text)]">{proposal.email.subject}</p>
              <pre className="mt-1.5 whitespace-pre-wrap font-sans text-xs leading-relaxed text-[var(--text-muted)]">
                {proposal.email.body}
              </pre>
            </>
          )}
        </div>
      )}

      {proposal.event && (
        <div className="mt-3 rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] p-3 text-sm">
          <p className="font-medium text-[var(--text)]">{proposal.event.title}</p>
          <p className="mt-1 text-xs text-[var(--text-muted)]">
            {proposal.event.startIst} → {proposal.event.endIst}
          </p>
          <p className="mt-1 font-mono text-xs text-[var(--text-muted)]">
            Time zone: {proposal.event.timeZone}
          </p>
          {proposal.event.attendees.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {proposal.event.attendees.map((addr) => (
                <span
                  key={addr}
                  className="rounded-md border border-[var(--warn)] px-1.5 py-0.5 font-mono text-xs"
                >
                  {addr}
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {proposal.sheetDiff && (
        <div className="mt-3 rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] p-3 text-sm">
          <p className="font-mono text-xs text-[var(--text-muted)]">
            Range: {proposal.sheetDiff.range}
          </p>
          {editing ? (
            <label className="mt-2 block text-xs text-[var(--text-muted)]">
              New value
              <input
                aria-label="New value"
                value={draftAfter}
                onChange={(e) => setDraftAfter(e.target.value)}
                className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-sm text-[var(--text)]"
              />
            </label>
          ) : (
            <table className="mt-2 w-full text-left text-xs">
              <thead>
                <tr className="text-[var(--text-muted)]">
                  <th className="py-1 pr-2 font-medium">Cell</th>
                  <th className="py-1 pr-2 font-medium">Before</th>
                  <th className="py-1 font-medium">After</th>
                </tr>
              </thead>
              <tbody>
                {proposal.sheetDiff.rows.map((row) => (
                  <tr key={row.cell} className="border-t border-[var(--border)] font-mono">
                    <td className="py-1.5 pr-2">{row.cell}</td>
                    <td className="py-1.5 pr-2 text-[var(--blocked)] line-through">{row.before}</td>
                    <td className="py-1.5 text-[var(--safe)]">{row.after}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      <div className="mt-3 space-y-1 text-xs text-[var(--text-muted)]">
        <p>
          <span className="font-semibold text-[var(--text)]">Why the agent proposed this:</span>{" "}
          {proposal.reason}
        </p>
        <p>Sources: {proposal.sources.join(" · ")}</p>
        <p className="font-mono">
          Hash: <span className="text-[var(--text)]">{proposal.argsHash.slice(0, 16)}…</span>
        </p>
      </div>

      {isActionable && (
        <div className="mt-4 flex flex-wrap gap-2">
          {editing ? (
            <>
              <button
                type="button"
                onClick={handleSave}
                className="inline-flex items-center gap-1 rounded-lg bg-[var(--accent)] px-3 py-1.5 text-xs font-semibold text-[var(--accent-contrast)] hover:opacity-90"
              >
                <Check className="h-3.5 w-3.5" aria-hidden="true" />
                Save changes
              </button>
              <button
                type="button"
                onClick={() => setEditing(false)}
                className="rounded-lg border border-[var(--border)] px-3 py-1.5 text-xs font-semibold text-[var(--text)] hover:bg-[var(--surface-elevated)]"
              >
                Cancel
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                disabled={killSwitchOn}
                onClick={() => onApprove(proposal.id)}
                className="inline-flex items-center gap-1 rounded-lg bg-[var(--safe)] px-3 py-1.5 text-xs font-semibold text-[var(--safe-contrast)] disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Check className="h-3.5 w-3.5" aria-hidden="true" />
                Approve
              </button>
              <button
                type="button"
                onClick={() => setEditing(true)}
                className="inline-flex items-center gap-1 rounded-lg border border-[var(--border)] bg-[var(--surface-elevated)] px-3 py-1.5 text-xs font-semibold text-[var(--text)] hover:opacity-90"
              >
                <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                Edit
              </button>
              <button
                type="button"
                onClick={() => onReject(proposal.id)}
                className="inline-flex items-center gap-1 rounded-lg border border-[var(--blocked)] px-3 py-1.5 text-xs font-semibold text-[var(--blocked)] hover:opacity-90"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
                Reject
              </button>
            </>
          )}
        </div>
      )}

      {isActionable && killSwitchOn && (
        <p className="mt-2 flex items-center gap-1 text-xs text-[var(--blocked)]">
          <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
          Kill switch is ON — approving writes is disabled in Settings.
        </p>
      )}
    </motion.article>
  );
}
