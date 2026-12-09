import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  clearAuthToken,
  getAuthToken,
  getMe,
  login as apiLogin,
  postOnboarded,
  register as apiRegister,
  resetPassword as apiResetPassword,
  setAuthToken,
} from "../api/client";
import type { AuthUser } from "../types";
import { resetAccount } from "../lib/accountReset";
import { markOnboardedHere } from "../lib/onboarding";

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string) => Promise<void>;
  /** Set a new password from an emailed reset link, then sign in with it. */
  resetPassword: (token: string, password: string) => Promise<void>;
  /** Onboarding is finished or skipped: remembered here and on the account. */
  finishOnboarding: () => Promise<void>;
  /** Read the account again, after something changed it elsewhere (a confirmed email). */
  refreshUser: () => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const token = getAuthToken();
    if (token) {
      getMe()
        .then(setUser)
        .catch(() => clearAuthToken())
        .finally(() => setLoading(false));
    } else {
      setLoading(false);
    }
  }, []);

  const login = async (email: string, password: string) => {
    const data = await apiLogin(email, password);
    setAuthToken(data.access_token);
    const me = await getMe();
    setUser(me);
  };

  const register = async (email: string, password: string) => {
    const data = await apiRegister(email, password);
    setAuthToken(data.access_token);
    const me = await getMe();
    setUser(me);
  };

  const resetPassword = async (token: string, password: string) => {
    const data = await apiResetPassword(token, password);
    setAuthToken(data.access_token);
    const me = await getMe();
    setUser(me);
  };

  const finishOnboarding = useCallback(async () => {
    if (!user) return;
    markOnboardedHere(user.id);
    const token = getAuthToken();
    try {
      const me = await postOnboarded();
      // Signed out (or into another account) meanwhile: leave that alone.
      if (getAuthToken() === token) setUser(me);
    } catch {
      /* kept on this device; the account is told at the next sign-in */
    }
  }, [user]);

  const refreshUser = useCallback(async () => {
    const token = getAuthToken();
    if (!token) return;
    try {
      const me = await getMe();
      if (getAuthToken() === token) setUser(me);
    } catch {
      /* stays as it was; the next sign-in reads it again */
    }
  }, []);

  const logout = () => {
    clearAuthToken();
    resetAccount();
    setUser(null);
  };

  return (
    <AuthContext.Provider value={{ user, loading, login, register, resetPassword, finishOnboarding, refreshUser, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
