"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Moon, ShieldCheck, ShieldOff, Sun } from "lucide-react";
import { useAuth } from "./AuthProvider";

const NAV_ITEMS = [
  { href: "/workspace", label: "Workspace" },
  { href: "/activity", label: "Activity" },
  { href: "/settings", label: "Settings" },
];

export function AppShell({
  children,
  killSwitchOn = false,
}: {
  children: React.ReactNode;
  killSwitchOn?: boolean;
}) {
  const pathname = usePathname();
  const auth = useAuth();
  const [theme, setTheme] = useState<"dark" | "light">("dark");

  useEffect(() => {
    const saved = window.localStorage.getItem("woa-theme");
    const initial = saved === "light" ? "light" : "dark";
    setTheme(initial);
    document.documentElement.setAttribute("data-theme", initial);
  }, []);

  function toggleTheme() {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    document.documentElement.setAttribute("data-theme", next);
    window.localStorage.setItem("woa-theme", next);
  }

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)]">
      <header className="border-b border-[var(--border)] bg-[var(--surface)]">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <Link
            href="/"
            className="flex items-center gap-2 font-semibold tracking-tight text-[var(--text)]"
          >
            <ShieldCheck className="h-5 w-5 text-[var(--accent)]" aria-hidden="true" />
            <span>Workspace Ops</span>
          </Link>

          <nav aria-label="Primary" className="flex items-center gap-1 sm:gap-2">
            {NAV_ITEMS.map((item) => {
              const active = pathname === item.href;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`rounded-lg px-3 py-1.5 text-sm font-medium transition-colors ${
                    active
                      ? "bg-[var(--accent)] text-[var(--accent-contrast)]"
                      : "text-[var(--text-muted)] hover:bg-[var(--surface-elevated)] hover:text-[var(--text)]"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>

          <div className="flex items-center gap-2">
            {auth.connected && auth.email && (
              <span
                title={auth.email}
                className="hidden items-center gap-1.5 rounded-full border border-[var(--safe)] px-2.5 py-1 font-mono text-xs text-[var(--safe)] sm:inline-flex"
              >
                {auth.email}
              </span>
            )}
            {killSwitchOn ? (
              <span className="inline-flex items-center gap-1 rounded-full border border-[var(--blocked)] px-2.5 py-1 text-xs font-semibold text-[var(--blocked)]">
                <ShieldOff className="h-3.5 w-3.5" aria-hidden="true" />
                Writes paused
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 rounded-full border border-[var(--border)] px-2.5 py-1 text-xs font-medium text-[var(--safe)]">
                Approval gate on
              </span>
            )}
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
              className="rounded-lg border border-[var(--border)] bg-[var(--surface-elevated)] p-2 text-[var(--text)] hover:opacity-90"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4" aria-hidden="true" />
              )}
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-6">{children}</main>
    </div>
  );
}
