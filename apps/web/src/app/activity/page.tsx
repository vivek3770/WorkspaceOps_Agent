"use client";

import { useState } from "react";
import { Search } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { useDemo } from "@/components/DemoProvider";

export default function ActivityPage() {
  const { activity, settings } = useDemo();
  const [query, setQuery] = useState("");

  const filtered = activity.filter((entry) => {
    const q = query.trim().toLowerCase();
    if (!q) return true;
    return (
      entry.summary.toLowerCase().includes(q) ||
      entry.eventType.toLowerCase().includes(q) ||
      (entry.hashPrefix ?? "").toLowerCase().includes(q)
    );
  });

  return (
    <AppShell killSwitchOn={settings.killSwitchOn}>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-[var(--text)]">Activity log</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Append-only history of proposals, approvals, edits, and blocked actions.
          </p>
        </div>
        <div className="relative w-full max-w-xs">
          <Search
            className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--text-muted)]"
            aria-hidden="true"
          />
          <label htmlFor="activity-search" className="sr-only">
            Search activity log
          </label>
          <input
            id="activity-search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search events or hash…"
            className="w-full rounded-xl border border-[var(--border)] bg-[var(--surface)] py-2 pl-9 pr-3 text-sm text-[var(--text)]"
          />
        </div>
      </div>

      <div className="overflow-x-auto rounded-2xl border border-[var(--border)] bg-[var(--surface)]">
        <table className="w-full min-w-[600px] text-left text-sm">
          <thead className="border-b border-[var(--border)] text-xs text-[var(--text-muted)]">
            <tr>
              <th className="px-4 py-3 font-medium">Time</th>
              <th className="px-4 py-3 font-medium">Event</th>
              <th className="px-4 py-3 font-medium">Summary</th>
              <th className="px-4 py-3 font-medium">Hash</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((entry) => (
              <tr key={entry.id} className="border-t border-[var(--border)]">
                <td className="px-4 py-3 font-mono text-xs text-[var(--text-muted)]">
                  {entry.timestamp}
                </td>
                <td className="px-4 py-3">
                  <span
                    className={`rounded-full border px-2 py-0.5 font-mono text-xs font-semibold ${
                      entry.outcome === "safe"
                        ? "border-[var(--safe)] text-[var(--safe)]"
                        : entry.outcome === "blocked"
                          ? "border-[var(--blocked)] text-[var(--blocked)]"
                          : "border-[var(--warn)] text-[var(--warn)]"
                    }`}
                  >
                    {entry.eventType}
                  </span>
                </td>
                <td className="px-4 py-3 text-[var(--text)]">{entry.summary}</td>
                <td className="px-4 py-3 font-mono text-xs text-[var(--text-muted)]">
                  {entry.hashPrefix ? `${entry.hashPrefix}…` : "—"}
                </td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr>
                <td
                  colSpan={4}
                  className="px-4 py-8 text-center text-sm text-[var(--text-muted)]"
                >
                  No matching activity entries found.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </AppShell>
  );
}
