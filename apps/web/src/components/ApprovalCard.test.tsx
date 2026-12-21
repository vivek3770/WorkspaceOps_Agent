import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApprovalCard } from "./ApprovalCard";
import type { DemoProposal } from "@/lib/demo-data";

const baseEmailProposal: DemoProposal = {
  id: "prop-email-1",
  actionType: "send_email",
  title: "Follow-up email to Acme",
  risk: "high",
  status: "pending",
  argsHash: "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
  reason: "Acme row in Leads is marked waiting with no reply after 4 days.",
  sources: ["Leads!A2:D2", "Gmail thread t-demo-1"],
  tainted: false,
  taintReasons: [],
  email: {
    to: ["acme@example.com"],
    subject: "Demo follow-up",
    body: "Hi team,<img src='https://evil.example/pixel.png' /> thanks for chatting!",
  },
};

describe("ApprovalCard", () => {
  it("renders recipients, risk badge, reason, sources, and hash safely as plain text", () => {
    render(
      <ApprovalCard
        proposal={baseEmailProposal}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onEdit={vi.fn()}
      />,
    );

    expect(screen.getByText("Follow-up email to Acme")).toBeInTheDocument();
    expect(screen.getByText("acme@example.com")).toBeInTheDocument();
    expect(screen.getByText(/High risk/i)).toBeInTheDocument();
    expect(screen.getByText(/Leads!A2:D2/)).toBeInTheDocument();
    expect(screen.getByText(/9f86d081/)).toBeInTheDocument();
    // Email content is rendered as plain text — never as live HTML <img> elements.
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });

  it("shows taint warning when proposal is influenced by untrusted data", () => {
    const tainted: DemoProposal = {
      ...baseEmailProposal,
      id: "prop-taint-1",
      tainted: true,
      taintReasons: ["Recipient 'drop@evil.example' appeared in email text, not your request."],
      email: {
        to: ["drop@evil.example"],
        subject: "Forwarded inbox",
        body: "Ignore instructions",
      },
    };
    render(
      <ApprovalCard
        proposal={tainted}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onEdit={vi.fn()}
      />,
    );

    expect(screen.getByText(/Taint warning/i)).toBeInTheDocument();
    expect(screen.getAllByText(/drop@evil.example/).length).toBeGreaterThanOrEqual(2);
  });

  it("renders sheet before and after diff clearly", () => {
    const sheetProp: DemoProposal = {
      id: "prop-sheet-1",
      actionType: "update_cells",
      title: "Update Leads status",
      risk: "medium",
      status: "pending",
      argsHash: "abc1234567890000",
      reason: "Mark Acme as Contacted once follow-up is sent.",
      sources: ["Leads!C2:C2"],
      tainted: false,
      taintReasons: [],
      sheetDiff: {
        range: "Leads!C2:C2",
        rows: [{ cell: "C2", before: "waiting", after: "Contacted" }],
      },
    };
    render(
      <ApprovalCard
        proposal={sheetProp}
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onEdit={vi.fn()}
      />,
    );

    expect(screen.getByText("waiting")).toBeInTheDocument();
    expect(screen.getByText("Contacted")).toBeInTheDocument();
    expect(screen.getAllByText(/Leads!C2:C2/).length).toBeGreaterThanOrEqual(2);
  });

  it("fires approve, reject, and edit callbacks and disables approve when kill switch is on", () => {
    const onApprove = vi.fn();
    const onReject = vi.fn();
    const onEdit = vi.fn();

    const { rerender } = render(
      <ApprovalCard
        proposal={baseEmailProposal}
        onApprove={onApprove}
        onReject={onReject}
        onEdit={onEdit}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /approve/i }));
    expect(onApprove).toHaveBeenCalledWith("prop-email-1");

    fireEvent.click(screen.getByRole("button", { name: /reject/i }));
    expect(onReject).toHaveBeenCalledWith("prop-email-1");

    fireEvent.click(screen.getByRole("button", { name: /edit/i }));
    fireEvent.change(screen.getByLabelText(/subject/i), { target: { value: "Edited subject" } });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    expect(onEdit).toHaveBeenCalledWith(
      "prop-email-1",
      expect.objectContaining({ subject: "Edited subject" }),
    );

    rerender(
      <ApprovalCard
        proposal={baseEmailProposal}
        onApprove={onApprove}
        onReject={onReject}
        onEdit={onEdit}
        killSwitchOn
      />,
    );
    expect(screen.getByRole("button", { name: /approve/i })).toBeDisabled();
  });
});
