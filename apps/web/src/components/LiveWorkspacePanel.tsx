"use client";

import { useState } from "react";
import { CheckCircle2, Clock, Send, ShieldAlert } from "lucide-react";
import { ApprovalCard, type ProposalEditPayload } from "./ApprovalCard";
import { useAuth } from "./AuthProvider";
import type { DemoProposal, TimelineStep } from "@/lib/demo-data";

interface ApiProposal {
  id: string;
  action_type: "create_draft" | "send_email" | "create_event" | "update_cells";
  args: Record<string, unknown>;
  args_hash: string;
  status: string;
  tainted: boolean;
}

function mapApiProposal(p: ApiProposal): DemoProposal {
  const mappedStatus: DemoProposal["status"] =
    p.status === "executed" || p.status === "approved"
      ? "approved"
      : p.status === "rejected"
        ? "rejected"
        : p.status === "failed" || p.status === "blocked"
          ? "blocked"
          : "pending";

  const risk: DemoProposal["risk"] =
    p.action_type === "send_email"
      ? "high"
      : p.action_type === "create_draft"
        ? "low"
        : "medium";

  const base: DemoProposal = {
    id: p.id,
    actionType: p.action_type,
    title: p.action_type.replace("_", " "),
    risk,
    status: mappedStatus,
    argsHash: p.args_hash,
    reason: p.tainted
      ? "Flagged because external content or unmentioned recipients were involved."
      : "Proposed by Gemini from your connected Google account.",
    sources: ["Live Google account"],
    tainted: p.tainted,
    taintReasons: p.tainted ? ["Check recipients carefully before approving."] : [],
  };

  if (p.action_type === "send_email" || p.action_type === "create_draft") {
    const to = Array.isArray(p.args.to) ? p.args.to.map(String) : [];
    base.title = p.action_type === "send_email" ? "Send email" : "Create Gmail draft";
    base.email = {
      to,
      subject: String(p.args.subject ?? ""),
      body: String(p.args.body ?? ""),
    };
  } else if (p.action_type === "create_event") {
    base.title = String(p.args.title ?? "Create calendar event");
    base.event = {
      title: String(p.args.title ?? ""),
      startIst: String(p.args.start ?? ""),
      endIst: String(p.args.end ?? ""),
      timeZone: String(p.args.time_zone ?? "Asia/Kolkata"),
      attendees: Array.isArray(p.args.attendees) ? p.args.attendees.map(String) : [],
    };
  } else if (p.action_type === "update_cells") {
    const values = Array.isArray(p.args.values) ? (p.args.values as unknown[][]) : [];
    const firstAfter = String(values[0]?.[0] ?? "");
    base.title = `Update ${String(p.args.cell_range ?? "sheet")}`;
    base.sheetDiff = {
      range: String(p.args.cell_range ?? ""),
      rows: [{ cell: String(p.args.cell_range ?? ""), before: "(current)", after: firstAfter }],
    };
  }

  return base;
}

export function LiveWorkspacePanel() {
  const auth = useAuth();
  const [promptInput, setPromptInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [messages, setMessages] = useState<{ id: string; role: "user" | "assistant"; text: string }[]>(
    [],
  );
  const [timeline, setTimeline] = useState<TimelineStep[]>([]);
  const [proposals, setProposals] = useState<DemoProposal[]>([]);
  const [rawArgsById, setRawArgsById] = useState<Record<string, Record<string, unknown>>>({});

  async function handleRun(e: React.FormEvent) {
    e.preventDefault();
    const prompt = promptInput.trim();
    if (!prompt || !auth.csrfToken || busy) return;
    setBusy(true);
    setErrorMsg(null);
    setPromptInput("");
    const now = new Date().toLocaleTimeString("en-GB", { hour12: false });
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", text: prompt }]);
    setTimeline((prev) => [
      ...prev,
      {
        id: `t-${Date.now()}`,
        label: "Running Gemini agent…",
        detail: "Calling /api/runs with read + propose_* tools only",
        status: "waiting",
        time: now,
      },
    ]);

    try {
      const res = await fetch("/api/runs", {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": auth.csrfToken,
        },
        body: JSON.stringify({ user_request: prompt }),
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(body?.error?.message ?? `Request failed (${res.status})`);
      }

      const apiProps = (body.proposals ?? []) as ApiProposal[];
      const nextRaw: Record<string, Record<string, unknown>> = {};
      for (const p of apiProps) {
        nextRaw[p.id] = p.args;
      }
      setRawArgsById((prev) => ({ ...prev, ...nextRaw }));
      setProposals((prev) => [...apiProps.map(mapApiProposal), ...prev]);
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: "assistant",
          text: String(body.final_report || `Run finished with status: ${body.status}`),
        },
      ]);
      setTimeline((prev) => [
        ...prev,
        {
          id: `t-done-${Date.now()}`,
          label: `Run status: ${body.status}`,
          detail: `${apiProps.length} proposal(s) queued for human approval`,
          status: apiProps.length > 0 ? "waiting" : "done",
          time: new Date().toLocaleTimeString("en-GB", { hour12: false }),
        },
      ]);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not run agent.";
      setErrorMsg(msg);
      setTimeline((prev) => [
        ...prev,
        {
          id: `t-err-${Date.now()}`,
          label: "Run failed",
          detail: msg,
          status: "blocked",
          time: new Date().toLocaleTimeString("en-GB", { hour12: false }),
        },
      ]);
    } finally {
      setBusy(false);
    }
  }

  async function handleApprove(id: string) {
    if (!auth.csrfToken) return;
    setErrorMsg(null);
    const res = await fetch(`/api/proposals/${id}/approve`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": auth.csrfToken,
      },
      body: JSON.stringify({}),
    });
    const body = await res.json();
    if (!res.ok) {
      setErrorMsg(body?.error?.message ?? `Approve failed (${res.status})`);
      return;
    }
    setProposals((prev) =>
      prev.map((p) => (p.id === id ? { ...p, status: body.status === "executed" ? "approved" : "blocked" } : p)),
    );
  }

  async function handleReject(id: string) {
    if (!auth.csrfToken) return;
    setErrorMsg(null);
    const res = await fetch(`/api/proposals/${id}/reject`, {
      method: "POST",
      credentials: "include",
      headers: { "X-CSRF-Token": auth.csrfToken },
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      setErrorMsg(body?.error?.message ?? `Reject failed (${res.status})`);
      return;
    }
    setProposals((prev) => prev.map((p) => (p.id === id ? { ...p, status: "rejected" } : p)));
  }

  async function handleEdit(id: string, changes: ProposalEditPayload) {
    if (!auth.csrfToken) return;
    setErrorMsg(null);
    const current = { ...(rawArgsById[id] ?? {}) };
    if (changes.subject !== undefined) current.subject = changes.subject;
    if (changes.body !== undefined) current.body = changes.body;
    if (changes.afterValue !== undefined) current.values = [[changes.afterValue]];
    const res = await fetch(`/api/proposals/${id}/edit`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": auth.csrfToken,
      },
      body: JSON.stringify({ args: current }),
    });
    const body = await res.json();
    if (!res.ok) {
      setErrorMsg(body?.error?.message ?? `Edit failed (${res.status})`);
      return;
    }
    const updated = mapApiProposal(body as ApiProposal);
    setRawArgsById((prev) => ({ ...prev, [id]: body.args }));
    setProposals((prev) => prev.map((p) => (p.id === id ? updated : p)));
  }

  return (
    <div className="grid items-start gap-4 lg:grid-cols-12">
      <section className="flex flex-col rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-4 lg:sticky lg:top-4 lg:col-span-4 lg:h-[calc(100vh-11rem)]">
        <h2 className="text-sm font-semibold text-[var(--text)]">Live Request ({auth.llmModel})</h2>
        <div className="mt-3 flex-1 space-y-3 overflow-y-auto pr-1">
          {messages.length === 0 && (
            <p className="text-xs text-[var(--text-muted)]">
              Ask Gemini to search your test Gmail, check calendar free slots, or read a sheet
              (include the Spreadsheet ID for Sheets). Writes always pause for your approval.
            </p>
          )}
          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-xl p-3 text-sm leading-relaxed ${
                msg.role === "user"
                  ? "bg-[var(--surface-elevated)] text-[var(--text)]"
                  : "border border-[var(--border)] text-[var(--text-muted)]"
              }`}
            >
              <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--accent)]">
                {msg.role === "user" ? "You" : "Gemini Agent"}
              </p>
              {msg.text}
            </div>
          ))}
        </div>
        {errorMsg && (
          <p role="alert" className="mt-2 rounded-lg border border-[var(--blocked)] p-2 text-xs text-[var(--blocked)]">
            {errorMsg}
          </p>
        )}
        <form onSubmit={(e) => void handleRun(e)} className="mt-3 flex gap-2">
          <label htmlFor="live-prompt" className="sr-only">
            Ask Gemini
          </label>
          <input
            id="live-prompt"
            value={promptInput}
            onChange={(e) => setPromptInput(e.target.value)}
            disabled={busy}
            placeholder="e.g. Search my emails for demo follow-up"
            className="min-w-0 flex-1 rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm text-[var(--text)]"
          />
          <button
            type="submit"
            disabled={busy}
            aria-label="Send live request"
            className="inline-flex items-center justify-center rounded-xl bg-[var(--accent)] px-3.5 py-2 text-[var(--accent-contrast)] disabled:opacity-50"
          >
            <Send className="h-4 w-4" aria-hidden="true" />
          </button>
        </form>
      </section>

      <section className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-4 lg:sticky lg:top-4 lg:col-span-3 lg:max-h-[calc(100vh-11rem)] lg:overflow-y-auto">
        <h2 className="text-sm font-semibold text-[var(--text)]">Live timeline</h2>
        <ol className="mt-3 space-y-3">
          {timeline.length === 0 && (
            <li className="text-xs text-[var(--text-muted)]">No live runs yet.</li>
          )}
          {timeline.map((step) => (
            <li
              key={step.id}
              className="rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] p-3"
            >
              <div className="flex items-start gap-2">
                {step.status === "done" ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[var(--safe)]" />
                ) : step.status === "blocked" ? (
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--blocked)]" />
                ) : (
                  <Clock className="mt-0.5 h-4 w-4 shrink-0 text-[var(--warn)]" />
                )}
                <div>
                  <p className="text-xs font-semibold text-[var(--text)]">{step.label}</p>
                  <p className="mt-0.5 text-xs text-[var(--text-muted)]">{step.detail}</p>
                  <p className="mt-1 font-mono text-[11px] text-[var(--text-muted)]">{step.time}</p>
                </div>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className="space-y-4 lg:col-span-5">
        <h2 className="pb-1 text-sm font-semibold text-[var(--text)]">Approval queue</h2>
        {proposals.length === 0 && (
          <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5 text-sm text-[var(--text-muted)]">
            No pending live proposals yet. When Gemini proposes a draft, email, event, or sheet
            edit, it appears here for your approval.
          </div>
        )}
        {proposals.map((proposal) => (
          <ApprovalCard
            key={proposal.id}
            proposal={proposal}
            onApprove={(id) => void handleApprove(id)}
            onReject={(id) => void handleReject(id)}
            onEdit={(id, changes) => void handleEdit(id, changes)}
          />
        ))}
      </section>
    </div>
  );
}
