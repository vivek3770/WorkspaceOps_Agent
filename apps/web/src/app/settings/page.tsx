"use client";

import { useState } from "react";
import { ShieldOff } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { useAuth } from "@/components/AuthProvider";
import { useDemo } from "@/components/DemoProvider";

export default function SettingsPage() {
  const { settings, updateSettings, resetDemo } = useDemo();
  const auth = useAuth();
  const [domainsInput, setDomainsInput] = useState(settings.allowedDomains.join(", "));
  const [savedNotice, setSavedNotice] = useState(false);

  function savePolicy(e: React.FormEvent) {
    e.preventDefault();
    const cleaned = domainsInput
      .split(",")
      .map((d) => d.trim().toLowerCase())
      .filter(Boolean);
    updateSettings({ allowedDomains: cleaned });
    setSavedNotice(true);
    setTimeout(() => setSavedNotice(false), 2500);
  }

  return (
    <AppShell killSwitchOn={settings.killSwitchOn}>
      <h1 className="text-2xl font-bold text-[var(--text)]">Settings</h1>
      <p className="mt-1 text-sm text-[var(--text-muted)]">
        Connected account, recipient allowlist, daily send limit, and emergency kill switch.
      </p>

      <div className="mt-6 grid gap-5 lg:grid-cols-2">
        <section className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
          <h2 className="text-base font-semibold text-[var(--text)]">Connected Google account</h2>
          <p className="mt-2 font-mono text-sm text-[var(--text)]">
            {auth.connected && auth.email ? auth.email : "Not connected (using demo mode)"}
          </p>
          <p className="mt-1 text-xs text-[var(--text-muted)]">
            In OAuth Testing mode, refresh tokens expire after about 7 days. Use Reconnect Google
            whenever prompted.
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <a
              href="/api/auth/google/login"
              className="rounded-xl bg-[var(--accent)] px-4 py-2 text-xs font-semibold text-[var(--accent-contrast)] hover:opacity-90"
            >
              {auth.connected ? "Reconnect Google" : "Connect Google"}
            </a>
            {auth.connected && (
              <button
                type="button"
                onClick={() => void auth.signOut()}
                className="rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] px-4 py-2 text-xs font-semibold text-[var(--text)]"
              >
                Sign out
              </button>
            )}
            <button
              type="button"
              onClick={resetDemo}
              className="rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] px-4 py-2 text-xs font-semibold text-[var(--text)]"
            >
              Reset demo data
            </button>
          </div>
        </section>

        <section className="rounded-2xl border border-[var(--blocked)] bg-[var(--surface)] p-5">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="flex items-center gap-2 text-base font-semibold text-[var(--blocked)]">
                <ShieldOff className="h-4 w-4" aria-hidden="true" />
                Emergency kill switch
              </h2>
              <p className="mt-1 text-xs text-[var(--text-muted)]">
                Immediately disables every write action while keeping read-only inspection and the
                audit log available.
              </p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={settings.killSwitchOn}
              onClick={() => updateSettings({ killSwitchOn: !settings.killSwitchOn })}
              className={`rounded-full px-4 py-2 text-xs font-semibold ${
                settings.killSwitchOn
                  ? "bg-[var(--blocked)] text-white"
                  : "border border-[var(--border)] bg-[var(--surface-elevated)] text-[var(--text)]"
              }`}
            >
              {settings.killSwitchOn ? "ON (Writes stopped)" : "OFF"}
            </button>
          </div>
        </section>

        <section className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5 lg:col-span-2">
          <h2 className="text-base font-semibold text-[var(--text)]">Safety policy limits</h2>
          <form onSubmit={savePolicy} className="mt-4 grid gap-4 sm:grid-cols-2">
            <label className="block text-xs font-medium text-[var(--text-muted)]">
              Allowed recipient domains (comma-separated)
              <input
                value={domainsInput}
                onChange={(e) => setDomainsInput(e.target.value)}
                className="mt-1 w-full rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2 font-mono text-sm text-[var(--text)]"
              />
            </label>
            <label className="block text-xs font-medium text-[var(--text-muted)]">
              Daily email send cap
              <input
                type="number"
                min={1}
                max={100}
                value={settings.dailySendCap}
                onChange={(e) => updateSettings({ dailySendCap: Number(e.target.value) || 1 })}
                className="mt-1 w-full rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2 font-mono text-sm text-[var(--text)]"
              />
            </label>
            <div className="flex items-center gap-3 sm:col-span-2">
              <button
                type="submit"
                className="rounded-xl bg-[var(--accent)] px-4 py-2 text-xs font-semibold text-[var(--accent-contrast)] hover:opacity-90"
              >
                Save limits
              </button>
              {savedNotice && (
                <span className="text-xs font-medium text-[var(--safe)]">Saved in demo mode.</span>
              )}
            </div>
          </form>
        </section>
      </div>
    </AppShell>
  );
}
