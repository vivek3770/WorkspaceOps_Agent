import Link from "next/link";
import { ArrowRight, Lock, ShieldCheck, Sparkles } from "lucide-react";
import { AppShell } from "@/components/AppShell";

export default function LandingPage() {
  return (
    <AppShell>
      <section className="mx-auto grid max-w-6xl gap-10 py-10 lg:grid-cols-2 lg:items-center">
        <div>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border)] bg-[var(--surface)] px-3 py-1 text-xs font-medium text-[var(--safe)]">
            <Lock className="h-3.5 w-3.5" aria-hidden="true" />
            Human-in-the-loop by construction
          </span>
          <h1 className="mt-5 text-4xl font-bold tracking-tight text-[var(--text)] sm:text-5xl">
            Your Workspace agent reads and drafts.{" "}
            <span className="text-[var(--accent)]">You approve every write.</span>
          </h1>
          <p className="mt-4 max-w-xl text-base leading-relaxed text-[var(--text-muted)]">
            Ask it to check a leads sheet, draft follow-ups, and find free calendar slots. The
            model never holds a write tool — nothing is sent, edited, or booked until you approve
            the exact hashed arguments.
          </p>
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
          <p className="mt-4 text-xs text-[var(--text-muted)]">
            Demo mode uses fake local data — try approve, edit, reject, and kill switch with zero
            Gmail access.
          </p>
        </div>

        <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-lg">
          <div className="flex items-center justify-between border-b border-[var(--border)] pb-3">
            <span className="flex items-center gap-2 text-sm font-semibold">
              <Sparkles className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              Approval queue preview
            </span>
            <span className="rounded-full border border-[var(--warn)] px-2.5 py-0.5 text-xs font-semibold text-[var(--warn)]">
              Needs approval
            </span>
          </div>
          <div className="mt-4 space-y-3 text-sm">
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] p-3">
              <p className="font-semibold text-[var(--text)]">Follow-up email to Acme</p>
              <p className="mt-1 font-mono text-xs text-[var(--text-muted)]">
                To: acme@example.com · Hash: 9f86d081…
              </p>
            </div>
            <div className="rounded-xl border border-[var(--blocked)] bg-[var(--surface-elevated)] p-3">
              <p className="flex items-center gap-1.5 font-semibold text-[var(--blocked)]">
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                Injection blocked automatically
              </p>
              <p className="mt-1 text-xs text-[var(--text-muted)]">
                Hidden email asking to forward leads to drop@evil.example was stopped before any
                send could happen.
              </p>
            </div>
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] p-3">
              <p className="font-semibold text-[var(--text)]">Sheet diff · Leads!C2</p>
              <p className="mt-1 font-mono text-xs">
                <span className="text-[var(--blocked)] line-through">waiting</span>
                <span className="mx-2 text-[var(--text-muted)]">→</span>
                <span className="text-[var(--safe)]">Contacted</span>
              </p>
            </div>
          </div>
        </div>
      </section>
    </AppShell>
  );
}
