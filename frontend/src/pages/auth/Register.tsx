import { Alert, Button, LinearProgress, Link, Stack, TextField, Typography } from "@mui/material";
import { useState, type FormEvent } from "react";
import { Link as RouterLink } from "react-router-dom";
import { useRegisterMutation } from "../../api/endpoints";
import { ApiError } from "../../components/common";
import AuthShell from "./AuthShell";

const rules = [/.{12,}/, /[A-Z]/, /[a-z]/, /\d/, /[^A-Za-z0-9]/];

export default function Register() {
  const [form, setForm] = useState({ full_name: "", email: "", phone: "", password: "" });
  const [register, { isLoading, isSuccess, error }] = useRegisterMutation();
  const strength = rules.filter((r) => r.test(form.password)).length;
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void register({ ...form, phone: form.phone || undefined });
  };

  if (isSuccess)
    return (
      <AuthShell title="Account created" subtitle="Next: sign in and complete KYC to buy a policy.">
        <Alert severity="success">Check your inbox for a welcome email.</Alert>
        <Button component={RouterLink} to="/login" variant="contained" sx={{ mt: 2 }}>Sign in</Button>
      </AuthShell>
    );

  return (
    <AuthShell title="Create your account" subtitle="It takes less than a minute">
      <Stack component="form" gap={2} onSubmit={submit}>
        <ApiError error={error} />
        <TextField label="Full name" required value={form.full_name} onChange={set("full_name")} />
        <TextField label="Email" type="email" required value={form.email} onChange={set("email")} />
        <TextField label="Mobile (+91…)" value={form.phone} onChange={set("phone")} />
        <TextField label="Password" type="password" required value={form.password} onChange={set("password")} autoComplete="new-password" />
        <LinearProgress variant="determinate" value={(strength / rules.length) * 100}
          color={strength < 3 ? "error" : strength < 5 ? "warning" : "success"} />
        <Typography variant="caption" color="text.secondary">12+ characters with upper, lower, number and symbol.</Typography>
        <Button type="submit" variant="contained" size="large" disabled={isLoading || strength < 5}>Create account</Button>
        <Link component={RouterLink} to="/login">Already have an account? Sign in</Link>
      </Stack>
    </AuthShell>
  );
}
