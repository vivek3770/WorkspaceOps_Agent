import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "./AuthProvider";
import { LandingAuthActions } from "./LandingAuthActions";

describe("LandingAuthActions", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows Connect Google when /api/me returns 401", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: false, status: 401 }),
    );
    render(
      <AuthProvider>
        <LandingAuthActions />
      </AuthProvider>,
    );
    expect(await screen.findByRole("link", { name: /connect google/i })).toBeInTheDocument();
  });

  it("shows connected account and triggers CSRF-protected sign out", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          email: "monkey.d.lufffy3770@gmail.com",
          display_name: "Monkey D Luffy",
          needs_reconnect: false,
          csrf_token: "csrf-123",
        }),
      })
      .mockResolvedValueOnce({ ok: true, status: 200 })
      .mockResolvedValueOnce({ ok: false, status: 401 });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <AuthProvider>
        <LandingAuthActions />
      </AuthProvider>,
    );

    expect(await screen.findByText(/Monkey D Luffy/)).toBeInTheDocument();
    expect(screen.getByText(/monkey\.d\.lufffy3770@gmail\.com/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /sign out/i }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith("/api/auth/logout", {
        method: "POST",
        credentials: "include",
        headers: { "X-CSRF-Token": "csrf-123" },
      });
    });
    expect(await screen.findByRole("link", { name: /connect google/i })).toBeInTheDocument();
  });
});
