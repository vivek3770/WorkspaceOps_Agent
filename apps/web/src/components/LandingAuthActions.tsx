"use client";

import Link from "next/link";
import { ArrowRight, CheckCircle2, LogOut } from "lucide-react";
import { useAuth } from "./AuthProvider";

export function LandingAuthActions() {
  const { loading, connected, email, displayName, needsReconnect, signOut } = useAuth();

  if (loading) {
    return (
      <div className="mt-7 flex flex-wrap items-center gap-3">
        <Link
          href="/workspace"
          className="inline-flex items-center gap-2 rounded-xl bg-[var(--accent)] px-5 py-3 text-sm font-semibold text-[var(--accent-contrast)] hover:opacity-90"
        >
          Try demo
          <ArrowRight className="h-4 w-4" aria-hidden="true" />
        </Link>
        <span className="text-xs text-[var(--text-muted)]">Checking Google session…</span>
      </div>
    );
  }

  if (connected && email) {
    return (
      <div className="mt-7 space-y-3">
        <div
          className={`inline-flex flex-wrap items-center gap-2 rounded-xl border bg-[var(--surface)] px-4 py-2.5 text-sm ${
            needsReconnect ? "border-[var(--warn)]" : "border-[var(--safe)]"
          }`}
        >
          <CheckCircle2
            className={`h-4 w-4 shrink-0 ${
              needsReconnect ? "text-[var(--warn)]" : "text-[var(--safe)]"
            }`}
            aria-hidden="true"
          />
          <span className="font-medium text-[var(--text)]">
            {needsReconnect ? "Reconnect needed:" : "Connected as"}{" "}
            <strong className="font-mono text-xs">{displayName || email}</strong>
            {displayName && displayName !== email ? (
              <span className="ml-1 font-mono text-xs text-[var(--text-muted)]">({email})</span>
            ) : null}
          </span>
        </div>

        <div className="flex flex-wrap gap-3">
          <Link
            href="/workspace"
            className="inline-flex items-center gap-2 rounded-xl bg-[var(--accent)] px-5 py-3 text-sm font-semibold text-[var(--accent-contrast)] hover:opacity-90"
          >
            Open workspace
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
          {needsReconnect && (
            <a
              href="/api/auth/google/login"
              className="inline-flex items-center gap-2 rounded-xl border border-[var(--warn)] bg-[var(--surface)] px-5 py-3 text-sm font-semibold text-[var(--warn)] hover:opacity-90"
            >
              Reconnect Google
            </a>
          )}
          <button
            type="button"
            onClick={() => void signOut()}
            className="inline-flex items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-5 py-3 text-sm font-semibold text-[var(--text)] hover:bg-[var(--surface-elevated)]"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
            Sign out
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="mt-7 flex flex-wrap gap-3">
      <Link
        href="/workspace"
        className="inline-flex items-center gap-2 rounded-xl bg-[var(--accent)] px-5 py-3 text-sm font-semibold text-[var(--accent-contrast)] hover:opacity-90"
      >
        Try demo
        <ArrowRight className="h-4 w-4" aria-hidden="true" />
      </Link>
      <a
        href="/api/auth/google/login"
        className="inline-flex items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-5 py-3 text-sm font-semibold text-[var(--text)] hover:bg-[var(--surface-elevated)]"
      >
        Connect Google
      </a>
    </div>
  );
}
