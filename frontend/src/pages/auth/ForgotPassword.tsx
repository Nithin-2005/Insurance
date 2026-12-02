import { Alert, Button, Link, Stack, TextField } from "@mui/material";
import { useState, type FormEvent } from "react";
import { Link as RouterLink } from "react-router-dom";
import { useForgotPasswordMutation } from "../../api/endpoints";
import AuthShell from "./AuthShell";

export default function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [send, { isLoading, isSuccess }] = useForgotPasswordMutation();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void send({ email });
  };
  return (
    <AuthShell title="Reset password" subtitle="We'll email you a link that expires in 15 minutes">
      <Stack component="form" gap={2} onSubmit={submit}>
        {isSuccess && <Alert severity="success">If an account exists for {email}, a reset link is on its way.</Alert>}
        <TextField label="Email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <Button type="submit" variant="contained" disabled={isLoading}>Send reset link</Button>
        <Link component={RouterLink} to="/login">Back to sign in</Link>
      </Stack>
    </AuthShell>
  );
}
