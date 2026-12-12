import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  HttpError,
  clearAuthToken,
  getAuthToken,
  getMe,
  login as apiLogin,
  onSignInEnded,
  postOnboarded,
  register as apiRegister,
  resetPassword as apiResetPassword,
  saveSignIn,
  signOut,
} from "../api/client";
import { noteSessionExpired } from "./notices";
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
        .catch((err) => {
          if (err instanceof HttpError && err.status === 401) clearAuthToken();
        })
        .finally(() => setLoading(false));
    } else {
      setLoading(false);
    }
  }, []);

  // The engine ended this sign-in (signed out from another device, unused for
  // 30 days, or the password was reset): back to the sign-in screen, saying why.
  useEffect(
    () =>
      onSignInEnded(() => {
        noteSessionExpired();
        resetAccount();
        setUser(null);
      }),
    []
  );

  const login = async (email: string, password: string) => {
    saveSignIn(await apiLogin(email, password));
    setUser(await getMe());
  };

  const register = async (email: string, password: string) => {
    saveSignIn(await apiRegister(email, password));
    setUser(await getMe());
  };

  const resetPassword = async (token: string, password: string) => {
    saveSignIn(await apiResetPassword(token, password));
    setUser(await getMe());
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

  const logout = useCallback(() => {
    void signOut();
    resetAccount();
    setUser(null);
  }, []);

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
