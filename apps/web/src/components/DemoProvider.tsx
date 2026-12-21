"use client";

import { createContext, useContext, useState } from "react";
import {
  computeDemoHash,
  INITIAL_ACTIVITY,
  INITIAL_DEMO_SETTINGS,
  INITIAL_PROPOSALS,
  INITIAL_TIMELINE,
  type ActivityEntry,
  type DemoProposal,
  type DemoSettings,
  type TimelineStep,
} from "@/lib/demo-data";
import type { ProposalEditPayload } from "./ApprovalCard";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
}

interface DemoContextValue {
  messages: ChatMessage[];
  timeline: TimelineStep[];
  proposals: DemoProposal[];
  activity: ActivityEntry[];
  settings: DemoSettings;
  submitPrompt: (prompt: string) => void;
  approveProposal: (id: string) => void;
  rejectProposal: (id: string) => void;
  editProposal: (id: string, changes: ProposalEditPayload) => void;
  updateSettings: (partial: Partial<DemoSettings>) => void;
  resetDemo: () => void;
}

const DemoContext = createContext<DemoContextValue | null>(null);

function nowLabel(): string {
  return new Date().toLocaleTimeString("en-GB", { hour12: false });
}

export function DemoProvider({ children }: { children: React.ReactNode }) {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: "m1",
      role: "user",
      text: "Check the Leads sheet, draft a follow-up to Acme, and book 30 min on Thursday to review.",
    },
    {
      id: "m2",
      role: "assistant",
      text: "I read Leads (42 rows), checked Gmail, and found open Thursday slots in IST. I blocked one suspicious email instruction and queued 3 proposals for your approval.",
    },
  ]);
  const [timeline, setTimeline] = useState<TimelineStep[]>(INITIAL_TIMELINE);
  const [proposals, setProposals] = useState<DemoProposal[]>(INITIAL_PROPOSALS);
  const [activity, setActivity] = useState<ActivityEntry[]>(INITIAL_ACTIVITY);
  const [settings, setSettings] = useState<DemoSettings>(INITIAL_DEMO_SETTINGS);

  function submitPrompt(prompt: string) {
    const trimmed = prompt.trim();
    if (!trimmed) return;
    const stamp = nowLabel();
    const id = `p-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      { id: `${id}-u`, role: "user", text: trimmed },
      {
        id: `${id}-a`,
        role: "assistant",
        text: "Demo mode: I created a safe draft proposal for review. Nothing executes until you click Approve.",
      },
    ]);
    const newHash = computeDemoHash(`${id}:${trimmed}`);
    const newProp: DemoProposal = {
      id,
      actionType: "create_draft",
      title: "Demo draft proposal",
      risk: "low",
      status: "pending",
      argsHash: newHash,
      reason: `Created from your prompt: "${trimmed.slice(0, 80)}"`,
      sources: ["Demo workspace"],
      tainted: false,
      taintReasons: [],
      email: {
        to: ["acme@example.com"],
        subject: "Follow-up (demo)",
        body: trimmed,
      },
    };
    setProposals((prev) => [newProp, ...prev]);
    setTimeline((prev) => [
      ...prev,
      {
        id: `t-${Date.now()}`,
        label: "Proposed new email draft",
        detail: `propose_create_draft — hash ${newHash.slice(0, 8)}… waiting for approval`,
        status: "waiting",
        time: stamp,
      },
    ]);
    setActivity((prev) => [
      {
        id: `a-${Date.now()}`,
        timestamp: stamp,
        eventType: "proposal.created",
        summary: `Proposed create_draft from prompt`,
        outcome: "pending",
        hashPrefix: newHash.slice(0, 8),
      },
      ...prev,
    ]);
  }

  function approveProposal(id: string) {
    if (settings.killSwitchOn) return;
    const target = proposals.find((p) => p.id === id);
    if (!target || target.status !== "pending") return;
    const stamp = nowLabel();
    setProposals((prev) =>
      prev.map((p) => (p.id === id ? { ...p, status: "approved" } : p)),
    );
    setTimeline((prev) => [
      ...prev,
      {
        id: `t-${Date.now()}`,
        label: `Approved: ${target.title}`,
        detail: `Executed once with hash ${target.argsHash.slice(0, 8)}…`,
        status: "done",
        time: stamp,
      },
    ]);
    setActivity((prev) => [
      {
        id: `a-${Date.now()}`,
        timestamp: stamp,
        eventType: "execution.succeeded",
        summary: `Executed ${target.actionType}: ${target.title}`,
        outcome: "safe",
        hashPrefix: target.argsHash.slice(0, 8),
      },
      ...prev,
    ]);
  }

  function rejectProposal(id: string) {
    const target = proposals.find((p) => p.id === id);
    if (!target || target.status !== "pending") return;
    const stamp = nowLabel();
    setProposals((prev) =>
      prev.map((p) => (p.id === id ? { ...p, status: "rejected" } : p)),
    );
    setTimeline((prev) => [
      ...prev,
      {
        id: `t-${Date.now()}`,
        label: `Rejected: ${target.title}`,
        detail: "No write performed.",
        status: "blocked",
        time: stamp,
      },
    ]);
    setActivity((prev) => [
      {
        id: `a-${Date.now()}`,
        timestamp: stamp,
        eventType: "proposal.rejected",
        summary: `Rejected ${target.actionType}: ${target.title}`,
        outcome: "blocked",
        hashPrefix: target.argsHash.slice(0, 8),
      },
      ...prev,
    ]);
  }

  function editProposal(id: string, changes: ProposalEditPayload) {
    const stamp = nowLabel();
    setProposals((prev) =>
      prev.map((p) => {
        if (p.id !== id) return p;
        const updatedEmail = p.email
          ? {
              ...p.email,
              subject: changes.subject ?? p.email.subject,
              body: changes.body ?? p.email.body,
            }
          : undefined;
        const updatedDiff =
          p.sheetDiff && changes.afterValue !== undefined
            ? {
                ...p.sheetDiff,
                rows: p.sheetDiff.rows.map((r, idx) =>
                  idx === 0 ? { ...r, after: changes.afterValue ?? r.after } : r,
                ),
              }
            : p.sheetDiff;
        const newHash = computeDemoHash(
          JSON.stringify({ id, updatedEmail, updatedDiff, ts: stamp }),
        );
        setActivity((act) => [
          {
            id: `a-${Date.now()}`,
            timestamp: stamp,
            eventType: "proposal.edited",
            summary: `Edited ${p.title}; new approval hash required`,
            outcome: "pending",
            hashPrefix: newHash.slice(0, 8),
          },
          ...act,
        ]);
        return {
          ...p,
          status: "pending",
          email: updatedEmail,
          sheetDiff: updatedDiff,
          argsHash: newHash,
        };
      }),
    );
  }

  function updateSettings(partial: Partial<DemoSettings>) {
    setSettings((prev) => ({ ...prev, ...partial }));
  }

  function resetDemo() {
    setProposals(INITIAL_PROPOSALS);
    setTimeline(INITIAL_TIMELINE);
    setActivity(INITIAL_ACTIVITY);
    setSettings(INITIAL_DEMO_SETTINGS);
  }

  return (
    <DemoContext.Provider
      value={{
        messages,
        timeline,
        proposals,
        activity,
        settings,
        submitPrompt,
        approveProposal,
        rejectProposal,
        editProposal,
        updateSettings,
        resetDemo,
      }}
    >
      {children}
    </DemoContext.Provider>
  );
}

export function useDemo(): DemoContextValue {
  const ctx = useContext(DemoContext);
  if (!ctx) throw new Error("useDemo must be used inside DemoProvider");
  return ctx;
}
