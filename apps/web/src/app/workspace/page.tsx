"use client";

import { useState } from "react";
import { CheckCircle2, Clock, Send, ShieldAlert } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ApprovalCard } from "@/components/ApprovalCard";
import { useDemo } from "@/components/DemoProvider";
import { EXAMPLE_PROMPTS } from "@/lib/demo-data";

type MobileTab = "chat" | "timeline" | "approvals";

export default function WorkspacePage() {
  const {
    messages,
    timeline,
    proposals,
    settings,
    submitPrompt,
    approveProposal,
    rejectProposal,
    editProposal,
  } = useDemo();
  const [promptInput, setPromptInput] = useState("");
  const [activeTab, setActiveTab] = useState<MobileTab>("approvals");

  const pendingCount = proposals.filter((p) => p.status === "pending").length;

  function handleSend(e: React.FormEvent) {
    e.preventDefault();
    if (!promptInput.trim()) return;
    submitPrompt(promptInput);
    setPromptInput("");
    setActiveTab("approvals");
  }

  return (
    <AppShell killSwitchOn={settings.killSwitchOn}>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold text-[var(--text)]">Mission Control</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Demo workspace · {pendingCount} proposal{pendingCount === 1 ? "" : "s"} waiting for
            approval
          </p>
        </div>
      </div>

      {/* Mobile / tablet tab switcher (shown below lg) */}
      <div
        role="tablist"
        aria-label="Workspace panels"
        className="mb-4 grid grid-cols-3 gap-2 lg:hidden"
      >
        {(
          [
            { id: "chat", label: "Chat" },
            { id: "timeline", label: "Timeline" },
            { id: "approvals", label: `Approvals (${pendingCount})` },
          ] as const
        ).map((tab) => (
          <button
            key={tab.id}
            role="tab"
            type="button"
            aria-selected={activeTab === tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`rounded-xl border px-2 py-2 text-xs font-semibold ${
              activeTab === tab.id
                ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-contrast)]"
                : "border-[var(--border)] bg-[var(--surface)] text-[var(--text-muted)]"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-12">
        {/* Left: Chat */}
        <section
          aria-label="Chat"
          className={`flex flex-col rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-4 lg:col-span-4 lg:flex ${
            activeTab === "chat" ? "flex" : "hidden"
          }`}
        >
          <h2 className="text-sm font-semibold text-[var(--text)]">Request</h2>
          <div className="mt-3 flex-1 space-y-3">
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
                  {msg.role === "user" ? "You" : "Agent"}
                </p>
                {msg.text}
              </div>
            ))}
          </div>

          <div className="mt-4">
            <p className="mb-2 text-xs font-medium text-[var(--text-muted)]">Try an example:</p>
            <div className="flex flex-wrap gap-1.5">
              {EXAMPLE_PROMPTS.slice(0, 2).map((example) => (
                <button
                  key={example}
                  type="button"
                  onClick={() => setPromptInput(example)}
                  className="rounded-lg border border-[var(--border)] bg-[var(--surface-elevated)] px-2.5 py-1 text-left text-xs text-[var(--text-muted)] hover:text-[var(--text)]"
                >
                  {example}
                </button>
              ))}
            </div>
          </div>

          <form onSubmit={handleSend} className="mt-4 flex gap-2">
            <label htmlFor="prompt-box" className="sr-only">
              Ask the agent
            </label>
            <input
              id="prompt-box"
              value={promptInput}
              onChange={(e) => setPromptInput(e.target.value)}
              placeholder="Ask to read, draft, or schedule…"
              className="min-w-0 flex-1 rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm text-[var(--text)]"
            />
            <button
              type="submit"
              aria-label="Send request"
              className="inline-flex items-center justify-center rounded-xl bg-[var(--accent)] px-3.5 py-2 text-[var(--accent-contrast)] hover:opacity-90"
            >
              <Send className="h-4 w-4" aria-hidden="true" />
            </button>
          </form>
        </section>

        {/* Middle: Live action timeline */}
        <section
          aria-label="Action timeline"
          className={`rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-4 lg:col-span-3 lg:block ${
            activeTab === "timeline" ? "block" : "hidden"
          }`}
        >
          <h2 className="text-sm font-semibold text-[var(--text)]">Live timeline</h2>
          <ol className="mt-3 space-y-3">
            {timeline.map((step) => (
              <li
                key={step.id}
                className="rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] p-3"
              >
                <div className="flex items-start gap-2">
                  {step.status === "done" ? (
                    <CheckCircle2
                      className="mt-0.5 h-4 w-4 shrink-0 text-[var(--safe)]"
                      aria-hidden="true"
                    />
                  ) : step.status === "blocked" ? (
                    <ShieldAlert
                      className="mt-0.5 h-4 w-4 shrink-0 text-[var(--blocked)]"
                      aria-hidden="true"
                    />
                  ) : (
                    <Clock
                      className="mt-0.5 h-4 w-4 shrink-0 text-[var(--warn)]"
                      aria-hidden="true"
                    />
                  )}
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-[var(--text)]">{step.label}</p>
                    <p className="mt-0.5 text-xs text-[var(--text-muted)]">{step.detail}</p>
                    <p className="mt-1 font-mono text-[11px] text-[var(--text-muted)]">
                      {step.time}
                    </p>
                  </div>
                </div>
              </li>
            ))}
          </ol>
        </section>

        {/* Right: Approval queue */}
        <section
          aria-label="Approval queue"
          className={`space-y-3 lg:col-span-5 lg:block ${
            activeTab === "approvals" ? "block" : "hidden"
          }`}
        >
          <h2 className="text-sm font-semibold text-[var(--text)]">Approval queue</h2>
          {proposals.map((proposal) => (
            <ApprovalCard
              key={proposal.id}
              proposal={proposal}
              onApprove={approveProposal}
              onReject={rejectProposal}
              onEdit={editProposal}
              killSwitchOn={settings.killSwitchOn}
            />
          ))}
        </section>
      </div>
    </AppShell>
  );
}
