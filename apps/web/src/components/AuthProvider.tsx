"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";

export interface AuthState {
  loading: boolean;
  connected: boolean;
  email: string | null;
  displayName: string | null;
  needsReconnect: boolean;
  csrfToken: string | null;
  llmMode: "live" | "demo";
  llmModel: string | null;
  signOut: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthState>({
  loading: false,
  connected: false,
  email: null,
  displayName: null,
  needsReconnect: false,
  csrfToken: null,
  llmMode: "demo",
  llmModel: null,
  signOut: async () => {},
  refresh: async () => {},
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [connected, setConnected] = useState(false);
  const [email, setEmail] = useState<string | null>(null);
  const [displayName, setDisplayName] = useState<string | null>(null);
  const [needsReconnect, setNeedsReconnect] = useState(false);
  const [csrfToken, setCsrfToken] = useState<string | null>(null);
  const [llmMode, setLlmMode] = useState<"live" | "demo">("demo");
  const [llmModel, setLlmModel] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const res = await fetch("/api/me", { credentials: "include" });
      if (!res.ok) {
        setConnected(false);
        setEmail(null);
        setDisplayName(null);
        setNeedsReconnect(false);
        setCsrfToken(null);
        setLlmMode("demo");
        setLlmModel(null);
        return;
      }
      const data = (await res.json()) as {
        email?: string;
        display_name?: string;
        needs_reconnect?: boolean;
        csrf_token?: string;
        llm_mode?: "live" | "demo";
        llm_model?: string;
      };
      setConnected(Boolean(data.email));
      setEmail(data.email ?? null);
      setDisplayName(data.display_name ?? null);
      setNeedsReconnect(Boolean(data.needs_reconnect));
      setCsrfToken(data.csrf_token ?? null);
      setLlmMode(data.llm_mode === "live" ? "live" : "demo");
      setLlmModel(data.llm_model ?? null);
    } catch {
      // Keep demo mode usable when API is unreachable (e.g., local offline preview).
      setConnected(false);
      setEmail(null);
      setDisplayName(null);
      setNeedsReconnect(false);
      setCsrfToken(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const signOut = useCallback(async () => {
    if (!csrfToken) return;
    const res = await fetch("/api/auth/logout", {
      method: "POST",
      credentials: "include",
      headers: { "X-CSRF-Token": csrfToken },
    });
    if (res.ok) {
      await refresh();
    }
  }, [csrfToken, refresh]);

  return (
    <AuthContext.Provider
      value={{
        loading,
        connected,
        email,
        displayName,
        needsReconnect,
        csrfToken,
        llmMode,
        llmModel,
        signOut,
        refresh,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  return useContext(AuthContext);
}
