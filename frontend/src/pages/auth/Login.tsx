import { Alert, Button, Link, Stack, TextField } from "@mui/material";
import { useState, type FormEvent } from "react";
import { Link as RouterLink, useLocation, useNavigate } from "react-router-dom";
import { useLoginMutation } from "../../api/endpoints";
import { useAppDispatch } from "../../app/store";
import { credentialsReceived, isStaff } from "../../features/auth/authSlice";
import AuthShell from "./AuthShell";

export default function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [otp, setOtp] = useState("");
  const [needsOtp, setNeedsOtp] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [login, { isLoading }] = useLoginMutation();
  const dispatch = useAppDispatch();
  const nav = useNavigate();
  const from = (useLocation().state as { from?: { pathname: string } } | null)?.from?.pathname;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    const res = await login({ email, password, ...(needsOtp ? { otp } : {}) });
    if ("data" in res && res.data) {
      dispatch(credentialsReceived(res.data));
      nav(from ?? (isStaff(res.data.roles) ? "/admin" : "/"), { replace: true });
    } else if ("error" in res) {
      const err = res.error as { status?: number; data?: { title?: string } };
      if (err.status === 401 && err.data?.title === "MFA code required") setNeedsOtp(true);
      else setError(err.status === 423 ? "Too many attempts. Try again in 15 minutes." : "Invalid email or password.");
    }
  };

  return (
    <AuthShell title="Welcome back" subtitle={needsOtp ? "Enter the 6-digit code from your authenticator app" : "Sign in to your account"}>
      <Stack component="form" gap={2} onSubmit={submit}>
        {error && <Alert severity="error">{error}</Alert>}
        <TextField label="Email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} disabled={needsOtp} />
        <TextField label="Password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} disabled={needsOtp} />
        {needsOtp && (
          <TextField label="Authenticator code" inputMode="numeric" autoFocus value={otp}
            onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))} required />
        )}
        <Button type="submit" variant="contained" size="large" disabled={isLoading}>{needsOtp ? "Verify" : "Sign in"}</Button>
        <Stack direction="row" justifyContent="space-between">
          <Link component={RouterLink} to="/forgot-password">Forgot password?</Link>
          <Link component={RouterLink} to="/register">Create account</Link>
        </Stack>
      </Stack>
    </AuthShell>
  );
}
