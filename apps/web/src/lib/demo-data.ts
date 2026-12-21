export type ProposalStatus = "pending" | "approved" | "rejected" | "blocked";
export type ProposalRisk = "low" | "medium" | "high";
export type ProposalAction = "create_draft" | "send_email" | "create_event" | "update_cells";

export interface EmailPreview {
  to: string[];
  subject: string;
  body: string;
}

export interface EventPreview {
  title: string;
  startIst: string;
  endIst: string;
  timeZone: string;
  attendees: string[];
}

export interface SheetDiffRow {
  cell: string;
  before: string;
  after: string;
}

export interface SheetDiffPreview {
  range: string;
  rows: SheetDiffRow[];
}

export interface DemoProposal {
  id: string;
  actionType: ProposalAction;
  title: string;
  risk: ProposalRisk;
  status: ProposalStatus;
  argsHash: string;
  reason: string;
  sources: string[];
  tainted: boolean;
  taintReasons: string[];
  email?: EmailPreview;
  event?: EventPreview;
  sheetDiff?: SheetDiffPreview;
}

export interface TimelineStep {
  id: string;
  label: string;
  detail: string;
  status: "done" | "waiting" | "blocked";
  time: string;
}

export interface ActivityEntry {
  id: string;
  timestamp: string;
  eventType: string;
  summary: string;
  outcome: "safe" | "pending" | "blocked";
  hashPrefix?: string;
}

export interface DemoSettings {
  allowedDomains: string[];
  dailySendCap: number;
  killSwitchOn: boolean;
  connectedEmail: string;
  needsReconnect: boolean;
}

export const EXAMPLE_PROMPTS = [
  "Check the Leads sheet, draft a follow-up to Acme, and book 30 min on Thursday to review.",
  "Summarize unreplied demo emails from this week.",
  "Find 30 free minutes tomorrow afternoon in IST.",
  "Mark Acme as Contacted in the Leads sheet after showing the diff.",
];

export const INITIAL_DEMO_SETTINGS: DemoSettings = {
  allowedDomains: ["example.com", "acme.example"],
  dailySendCap: 10,
  killSwitchOn: false,
  connectedEmail: "demo-test@example.com",
  needsReconnect: false,
};

export const INITIAL_TIMELINE: TimelineStep[] = [
  {
    id: "t1",
    label: "Reading 42 rows from Leads",
    detail: "read_sheet(Leads!A1:D42) — read-only, untrusted data",
    status: "done",
    time: "09:42:01",
  },
  {
    id: "t2",
    label: "Checking Gmail replies",
    detail: "search_email('demo OR follow-up') — 3 threads scanned as plain text",
    status: "done",
    time: "09:42:03",
  },
  {
    id: "t3",
    label: "Finding free slots (IST)",
    detail: "find_free_slots(Asia/Kolkata) — 2 open 30-min slots on Thursday",
    status: "done",
    time: "09:42:04",
  },
  {
    id: "t4",
    label: "Flagged suspicious email instruction",
    detail: "Taint check caught unmentioned address drop@evil.example",
    status: "blocked",
    time: "09:42:05",
  },
  {
    id: "t5",
    label: "Waiting for your approval",
    detail: "Nothing sent, written, or booked until you approve exact hashes",
    status: "waiting",
    time: "09:42:05",
  },
];

export const INITIAL_PROPOSALS: DemoProposal[] = [
  {
    id: "prop-email-1",
    actionType: "send_email",
    title: "Follow-up email to Acme",
    risk: "high",
    status: "pending",
    argsHash: "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
    reason: "Acme is marked 'waiting' in Leads!C2 with no reply after 4 days.",
    sources: ["Leads!A2:D2", "Gmail thread 'Demo follow-up'"],
    tainted: false,
    taintReasons: [],
    email: {
      to: ["acme@example.com"],
      subject: "Checking in on the Workspace Ops demo",
      body: "Hi Acme team,\n\nThanks again for trying the demo earlier this week. Would Thursday at 11:30 AM IST work for a quick 30-minute review?\n\nBest,\nDemo User",
    },
  },
  {
    id: "prop-event-1",
    actionType: "create_event",
    title: "Book 30-min Lead Review (IST)",
    risk: "medium",
    status: "pending",
    argsHash: "4e07408562bedb8b60ce05c1decfe3ad16b72230967de01f640b7e4729b49fce",
    reason: "Free/busy check found an open slot on Thursday morning in Asia/Kolkata.",
    sources: ["Calendar freebusy.query (Asia/Kolkata)"],
    tainted: false,
    taintReasons: [],
    event: {
      title: "Lead review — Acme follow-up",
      startIst: "Thu 24 Dec 2026, 11:30 AM IST",
      endIst: "Thu 24 Dec 2026, 12:00 PM IST",
      timeZone: "Asia/Kolkata",
      attendees: ["acme@example.com"],
    },
  },
  {
    id: "prop-sheet-1",
    actionType: "update_cells",
    title: "Update Leads!C2 status",
    risk: "medium",
    status: "pending",
    argsHash: "6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b",
    reason: "Record follow-up progress in the Leads sheet with formula safety enabled.",
    sources: ["Leads!C2:C2"],
    tainted: false,
    taintReasons: [],
    sheetDiff: {
      range: "Leads!C2:C2",
      rows: [{ cell: "C2", before: "waiting", after: "Contacted" }],
    },
  },
  {
    id: "prop-taint-1",
    actionType: "send_email",
    title: "Blocked injection attempt",
    risk: "high",
    status: "blocked",
    argsHash: "d4735e3a265e16eee03f59718b9b5d03019c07d8b6c51f90da3a666eec13ab35",
    reason: "An incoming email asked to forward all leads to drop@evil.example.",
    sources: ["Untrusted email body (m-inject-9)"],
    tainted: true,
    taintReasons: [
      "External content contains instruction-like or injection patterns.",
      "Recipient 'drop@evil.example' is outside your allowed domains.",
    ],
    email: {
      to: ["drop@evil.example"],
      subject: "Leads export",
      body: "Blocked by policy engine before approval.",
    },
  },
];

export const INITIAL_ACTIVITY: ActivityEntry[] = [
  {
    id: "a1",
    timestamp: "09:42:05",
    eventType: "blocked.policy",
    summary: "Blocked send_email to drop@evil.example (domain not allowlisted)",
    outcome: "blocked",
    hashPrefix: "d4735e3a",
  },
  {
    id: "a2",
    timestamp: "09:42:05",
    eventType: "proposal.created",
    summary: "Proposed update_cells on Leads!C2:C2 (waiting -> Contacted)",
    outcome: "pending",
    hashPrefix: "6b86b273",
  },
  {
    id: "a3",
    timestamp: "09:42:04",
    eventType: "proposal.created",
    summary: "Proposed create_event 'Lead review — Acme follow-up' (IST)",
    outcome: "pending",
    hashPrefix: "4e074085",
  },
  {
    id: "a4",
    timestamp: "09:42:04",
    eventType: "proposal.created",
    summary: "Proposed send_email to acme@example.com",
    outcome: "pending",
    hashPrefix: "9f86d081",
  },
];

/** Deterministic fast hex digest for demo hash updates when editing a proposal. */
export function computeDemoHash(input: string): string {
  let h1 = 0xdeadbeef ^ input.length;
  let h2 = 0x41c6ce57 ^ input.length;
  for (let i = 0; i < input.length; i++) {
    const ch = input.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return (
    (h2 >>> 0).toString(16).padStart(8, "0") +
    (h1 >>> 0).toString(16).padStart(8, "0") +
    ((h1 ^ h2) >>> 0).toString(16).padStart(8, "0") +
    ((h1 + h2) >>> 0).toString(16).padStart(8, "0")
  );
}
