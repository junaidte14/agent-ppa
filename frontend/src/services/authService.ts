import { apiClient } from "./apiClient";
export interface User { id?: string; email?: string; full_name?: string; role?: string; [key: string]: unknown }
export interface TokenResponse { access_token: string; refresh_token: string; token_type: string; expires_in: number; user: User }
export interface RegisterRequest { email: string; full_name: string; password: string }
export interface LoginRequest { email: string; password: string }
export const register = (data: RegisterRequest) => apiClient.post<TokenResponse>("/api/auth/register", data);
export const login = (data: LoginRequest) => apiClient.post<TokenResponse>("/api/auth/login", data);
export const getMe = () => apiClient.get<User>("/api/auth/me");
export const updateMe = (full_name: string) => apiClient.patch<User>("/api/auth/me", { full_name });
export const forgotPassword = (email: string) => apiClient.post<void>("/api/auth/forgot-password", { email });
export const resetPassword = (token: string, new_password: string) => apiClient.post<void>("/api/auth/reset-password", { token, new_password });
export const changePassword = (current_password: string, new_password: string) => apiClient.post<void>("/api/auth/change-password", { current_password, new_password });
export const logout = (refresh_token: string) => apiClient.post<void>("/api/auth/logout", { refresh_token });

export const deleteMyAccount = () => apiClient.delete<void>("/api/users/me");
