import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, type ReactNode } from "react";
import { ApiError, api } from "../api/client";
import type { MeOut } from "../api/types";

interface AuthValue {
  me: MeOut | null;
  loading: boolean;
  /** The API couldn't be reached, so we don't know who is signed in. */
  unreachable: boolean;
  retry: () => void;
  signInDemo: () => Promise<void>;
  signIn: (email: string, password: string, turnstileToken?: string) => Promise<void>;
  signUp: (shopName: string, email: string, password: string, turnstileToken?: string) => Promise<void>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

async function fetchMe(): Promise<MeOut | null> {
  try {
    return await api<MeOut>("/auth/me");
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) return null;
    throw e;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const { data, isLoading, isError, refetch } = useQuery({ queryKey: ["me"], queryFn: fetchMe, staleTime: 60_000 });

  const refresh = useCallback(async () => {
    qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
    await qc.invalidateQueries({ queryKey: ["me"] });
  }, [qc]);

  const value: AuthValue = {
    me: data ?? null,
    loading: isLoading,
    unreachable: isError && data === undefined,
    retry: () => void refetch(),
    signInDemo: async () => {
      await api("/auth/demo", { method: "POST" });
      await refresh();
    },
    signIn: async (email, password, turnstileToken) => {
      await api("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password, turnstile_token: turnstileToken ?? null }),
      });
      await refresh();
    },
    signUp: async (shopName, email, password, turnstileToken) => {
      await api("/auth/signup", {
        method: "POST",
        body: JSON.stringify({ shop_name: shopName, email, password, turnstile_token: turnstileToken ?? null }),
      });
      await refresh();
    },
    signOut: async () => {
      await api("/auth/logout", { method: "POST" }).catch(() => undefined);
      qc.setQueryData(["me"], null);
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
    },
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
