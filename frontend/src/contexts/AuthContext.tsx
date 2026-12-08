import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { getMe, login as loginRequest, logout as logoutRequest, register as registerRequest, type LoginRequest, type RegisterRequest, type User } from "../services/authService";
import { clearTokens, readTokens, writeTokens } from "../services/tokenStore";

interface AuthContextValue { user: User | null; isAuthenticated: boolean; isInitializing: boolean; login: (data: LoginRequest) => Promise<void>; register: (data: RegisterRequest) => Promise<void>; logout: () => Promise<void>; refreshUser: () => Promise<void>; }
const AuthContext = createContext<AuthContextValue | null>(null);
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [isInitializing, setIsInitializing] = useState(true);
  const acceptTokens = useCallback((result: {access_token: string; refresh_token: string; user: User}) => { writeTokens({accessToken: result.access_token, refreshToken: result.refresh_token}); setUser(result.user); }, []);
  const refreshUser = useCallback(async () => { const current = await getMe(); setUser(current); }, []);
  useEffect(() => {
    const handleUnauthorized = () => setUser(null);
    window.addEventListener("ppa:unauthorized", handleUnauthorized);
    let active = true;
    async function initialize() {
      if (!readTokens()) { if (active) setIsInitializing(false); return; }
      try { const current = await getMe(); if (active) setUser(current); }
      catch { clearTokens(); if (active) setUser(null); }
      finally { if (active) setIsInitializing(false); }
    }
    void initialize();
    return () => { active = false; window.removeEventListener("ppa:unauthorized", handleUnauthorized); };
  }, []);
  const login = useCallback(async (data: LoginRequest) => { const result = await loginRequest(data); acceptTokens(result); }, [acceptTokens]);
  const register = useCallback(async (data: RegisterRequest) => { const result = await registerRequest(data); acceptTokens(result); }, [acceptTokens]);
  const logout = useCallback(async () => {
    const tokens = readTokens();
    try { if (tokens?.refreshToken) await logoutRequest(tokens.refreshToken); }
    catch { /* Local sign-out must complete even if the server is unreachable. */ }
    finally { clearTokens(); setUser(null); }
  }, []);
  const value = useMemo(() => ({ user, isAuthenticated: Boolean(user), isInitializing, login, register, logout, refreshUser }), [user, isInitializing, login, register, logout, refreshUser]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
export function useAuth() { const value = useContext(AuthContext); if (!value) throw new Error("useAuth must be used within AuthProvider"); return value; }
