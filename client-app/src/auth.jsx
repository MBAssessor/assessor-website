/* eslint-disable react-refresh/only-export-components */
import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api } from "./api";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [me, setMe] = useState(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  const refreshMe = useCallback(async () => {
    setErr("");
    try {
      const data = await api("/api/me");
      setMe(data);
    } catch (e) {
      setMe(null);
      setErr(e.status===401?'':e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  const login = useCallback(
    async (email, password) => {
      setErr("");
      const res = await fetch("/api/auth/login", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "Accept": "application/json" },
        body: JSON.stringify({ email, password }),
      });

      const text = await res.text();

      if (!res.ok) {
        throw new Error(`Login failed (${res.status}): ${text || res.statusText}`);
      }

      let data = {};
      try {
        data = text ? JSON.parse(text) : {};
      } catch {
        data = {};
      }

      await refreshMe();
      return data;
    },
    [refreshMe]
  );

  const logout = useCallback(async () => {
    setErr("");
    await api("/api/auth/logout", { method: "POST" });
    await refreshMe();
  }, [refreshMe]);

  useEffect(() => {
    refreshMe();
  }, [refreshMe]);

  const value = useMemo(
    () => ({ me, loading, err, setErr, refreshMe, login, logout }),
    [me, loading, err, refreshMe, login, logout]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
