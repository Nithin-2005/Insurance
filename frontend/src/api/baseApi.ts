import {
  createApi,
  fetchBaseQuery,
  type BaseQueryFn,
  type FetchArgs,
  type FetchBaseQueryError,
} from "@reduxjs/toolkit/query/react";
import { credentialsReceived, loggedOut } from "../features/auth/authSlice";
import type { TokenResponse } from "../types";

const API_BASE = import.meta.env.VITE_API_BASE ?? "/api";

const raw = fetchBaseQuery({
  baseUrl: API_BASE,
  prepareHeaders: (headers, { getState }) => {
    const token = (getState() as { auth: { accessToken: string | null } }).auth.accessToken;
    if (token) headers.set("Authorization", `Bearer ${token}`);
    headers.set("X-Correlation-ID", crypto.randomUUID());
    return headers;
  },
});

/** Transparent access-token refresh with single-flight protection. */
let refreshing: Promise<boolean> | null = null;

const baseQueryWithReauth: BaseQueryFn<string | FetchArgs, unknown, FetchBaseQueryError> = async (
  args,
  api,
  extra,
) => {
  let result = await raw(args, api, extra);
  if (result.error?.status === 401) {
    const rt = (api.getState() as { auth: { refreshToken: string | null } }).auth.refreshToken;
    if (!rt) {
      api.dispatch(loggedOut());
      return result;
    }
    refreshing ??= (async () => {
      const r = await raw({ url: "/users/token/refresh", method: "POST", body: { refresh_token: rt } }, api, extra);
      if (r.data) api.dispatch(credentialsReceived(r.data as TokenResponse));
      else api.dispatch(loggedOut());
      return Boolean(r.data);
    })().finally(() => (refreshing = null));
    if (await refreshing) result = await raw(args, api, extra);
  }
  return result;
};

export const baseApi = createApi({
  reducerPath: "api",
  baseQuery: baseQueryWithReauth,
  tagTypes: ["Profile", "Policy", "PolicyType", "Claim", "Invoice", "Payment", "User", "Kyc", "AI"],
  endpoints: () => ({}),
});
