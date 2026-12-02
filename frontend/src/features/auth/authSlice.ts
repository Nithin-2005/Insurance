import { createSlice, type PayloadAction } from "@reduxjs/toolkit";
import type { Role, TokenResponse } from "../../types";

/**
 * Tokens live in memory (Redux) only - never localStorage - so XSS can't
 * exfiltrate them from storage. The refresh token is kept in sessionStorage
 * for tab reloads; production moves it to an HttpOnly SameSite=strict cookie
 * issued by APIM.
 */
interface AuthState {
  accessToken: string | null;
  refreshToken: string | null;
  roles: Role[];
}

const REFRESH_KEY = "if.rt";
const initial: AuthState = {
  accessToken: null,
  refreshToken: sessionStorage.getItem(REFRESH_KEY),
  roles: JSON.parse(sessionStorage.getItem("if.roles") ?? "[]") as Role[],
};

const authSlice = createSlice({
  name: "auth",
  initialState: initial,
  reducers: {
    credentialsReceived(state, action: PayloadAction<TokenResponse>) {
      state.accessToken = action.payload.access_token;
      state.refreshToken = action.payload.refresh_token;
      state.roles = action.payload.roles;
      sessionStorage.setItem(REFRESH_KEY, action.payload.refresh_token);
      sessionStorage.setItem("if.roles", JSON.stringify(action.payload.roles));
    },
    loggedOut(state) {
      state.accessToken = null;
      state.refreshToken = null;
      state.roles = [];
      sessionStorage.removeItem(REFRESH_KEY);
      sessionStorage.removeItem("if.roles");
    },
  },
});

export const { credentialsReceived, loggedOut } = authSlice.actions;
export default authSlice.reducer;

export const isStaff = (roles: Role[]) => roles.some((r) => r !== "customer");
