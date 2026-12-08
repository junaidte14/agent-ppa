import { apiClient } from "./apiClient";
export interface UserSettings { provider: string; model: string; temperature: number; max_tokens: number; [key: string]: unknown }
export interface ProviderCredential { provider: string; configured?: boolean; [key: string]: unknown }
export const getSettings = () => apiClient.get<UserSettings>("/api/settings");
export const updateSettings = (data: Pick<UserSettings,"provider"|"model"|"temperature"|"max_tokens">) => apiClient.put<UserSettings>("/api/settings", data);
export const setProviderKey = (provider: string, api_key: string) => apiClient.put<Record<string, unknown>>("/api/settings/provider-credentials", {provider, api_key});
export const deleteProviderKey = (provider: string) => apiClient.delete<void>(`/api/settings/provider-credentials/${encodeURIComponent(provider)}`);
