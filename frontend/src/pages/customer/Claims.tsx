import CloudUpload from "@mui/icons-material/CloudUpload";
import {
  Alert, Button, Card, CardContent, CardHeader, Grid2 as Grid, MenuItem, Stack, Step, StepLabel, Stepper, Table,
  TableBody, TableCell, TableHead, TableRow, TextField, Typography,
} from "@mui/material";
import { useState } from "react";
import { Link as RouterLink, useNavigate } from "react-router-dom";
import { useFileClaimMutation, useMyClaimsQuery, useMyPoliciesQuery, useUploadEvidenceMutation } from "../../api/endpoints";
import { ApiError, Empty, PageHeader, StatusChip } from "../../components/common";
import { date, inr } from "../../theme";
import type { Claim } from "../../types";

const TYPES = ["hospitalisation", "accident", "death", "theft", "fire", "flood", "vehicle_damage", "travel_medical", "other"];
const ACCEPT = "application/pdf,image/jpeg,image/png";

export function EvidenceUpload({ claimId }: { claimId: string }) {
  const [upload, { isLoading, error, isSuccess }] = useUploadEvidenceMutation();
  const [docType, setDocType] = useState("bill");
  return (
    <Stack direction={{ xs: "column", sm: "row" }} gap={2} alignItems={{ sm: "center" }}>
      <TextField select label="Document type" value={docType} onChange={(e) => setDocType(e.target.value)} sx={{ maxWidth: 220 }}>
        {["bill", "discharge_summary", "prescription", "fir", "photo", "repair_estimate", "other"].map((d) => <MenuItem key={d} value={d}>{d.replace("_", " ")}</MenuItem>)}
      </TextField>
      <Button component="label" variant="outlined" startIcon={<CloudUpload />} disabled={isLoading}>
        Upload evidence (PDF/JPG/PNG ≤10 MB)
        <input hidden type="file" accept={ACCEPT} onChange={(e) => {
          const f = e.target.files?.[0];
          if (f && f.size <= 10 * 1024 * 1024) void upload({ id: claimId, file: f, doc_type: docType });
          e.target.value = "";
        }} />
      </Button>
      {isSuccess && <Typography color="success.main">Uploaded ✓</Typography>}
      <ApiError error={error} />
    </Stack>
  );
}

export default function Claims() {
  const { data: policies = [] } = useMyPoliciesQuery();
  const { data: claims = [] } = useMyClaimsQuery();
  const [fileClaim, { data: filed, error, isLoading, reset }] = useFileClaimMutation();
  const [form, setForm] = useState({ policy_id: "", claim_type: "hospitalisation", incident_date: new Date().toISOString().slice(0, 10), description: "", amount_claimed: "" });
  const active = policies.filter((p) => p.status === "active");
  const step = filed ? 1 : 0;
  const nav = useNavigate();

  return (
    <>
      <PageHeader title="Claims" subtitle="File a claim, upload evidence and track progress" />
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, lg: 5 }}>
          <Card>
            <CardHeader title="Submit a claim" />
            <CardContent>
              <Stepper activeStep={step} sx={{ mb: 3 }}>
                <Step><StepLabel>Details</StepLabel></Step><Step><StepLabel>Evidence</StepLabel></Step><Step><StepLabel>Track</StepLabel></Step>
              </Stepper>
              {!filed ? (
                <Stack gap={2}>
                  <ApiError error={error} />
                  <TextField select label="Policy" value={form.policy_id} onChange={(e) => setForm({ ...form, policy_id: e.target.value })}>
                    {active.length === 0 && <MenuItem disabled>No active policies</MenuItem>}
                    {active.map((p) => <MenuItem key={p.id} value={p.id}>{p.policy_type.name} — {p.policy_number}</MenuItem>)}
                  </TextField>
                  <Stack direction="row" gap={2}>
                    <TextField select label="Type" value={form.claim_type} onChange={(e) => setForm({ ...form, claim_type: e.target.value })}>
                      {TYPES.map((t) => <MenuItem key={t} value={t}>{t.replace("_", " ")}</MenuItem>)}
                    </TextField>
                    <TextField label="Incident date" type="date" value={form.incident_date} onChange={(e) => setForm({ ...form, incident_date: e.target.value })} slotProps={{ inputLabel: { shrink: true } }} />
                  </Stack>
                  <TextField label="Amount claimed (₹)" type="number" value={form.amount_claimed} onChange={(e) => setForm({ ...form, amount_claimed: e.target.value })} />
                  <TextField label="What happened?" multiline minRows={4} value={form.description} helperText="At least 20 characters"
                    onChange={(e) => setForm({ ...form, description: e.target.value })} />
                  <Button variant="contained" disabled={isLoading || !form.policy_id || form.description.length < 20 || !form.amount_claimed}
                    onClick={() => void fileClaim(form)}>Submit claim</Button>
                </Stack>
              ) : (
                <ClaimFiled claim={filed} onDone={reset} />
              )}
            </CardContent>
          </Card>
        </Grid>
        <Grid size={{ xs: 12, lg: 7 }}>
          <Card>
            <CardHeader title="Track claims" />
            {claims.length === 0 ? <Empty text="No claims yet." /> : (
              <Table size="small">
                <TableHead><TableRow><TableCell>Claim</TableCell><TableCell>Type</TableCell><TableCell>Amount</TableCell><TableCell>Filed</TableCell><TableCell>Status</TableCell></TableRow></TableHead>
                <TableBody>{claims.map((c) => (
                  <TableRow key={c.id} hover onClick={() => nav(`/claims/${c.id}`)} sx={{ cursor: "pointer" }}>
                    <TableCell>{c.claim_number}</TableCell><TableCell>{c.claim_type.replace("_", " ")}</TableCell>
                    <TableCell>{inr(c.amount_claimed)}</TableCell><TableCell>{date(c.created_at)}</TableCell><TableCell><StatusChip status={c.status} /></TableCell>
                  </TableRow>
                ))}</TableBody>
              </Table>
            )}
          </Card>
        </Grid>
      </Grid>
    </>
  );
}

function ClaimFiled({ claim, onDone }: { claim: Claim; onDone: () => void }) {
  const msg: Record<string, string> = {
    approved: "Good news — your claim was fast-tracked and approved. Payout is initiated.",
    under_review: "Your claim is with a claims adjuster. Upload documents to speed things up.",
    investigation: "Your claim needs additional verification. Please upload all supporting documents.",
    rejected: "Your claim could not be accepted. See the reason on the claim page.",
  };
  return (
    <Stack gap={2}>
      <Alert severity={claim.status === "rejected" ? "error" : "success"}>
        Claim <b>{claim.claim_number}</b> submitted. {msg[claim.status] ?? ""}
      </Alert>
      {claim.status !== "approved" && claim.status !== "rejected" && <EvidenceUpload claimId={claim.id} />}
      <Stack direction="row" gap={1}>
        <Button component={RouterLink} to={`/claims/${claim.id}`} variant="contained">Track claim</Button>
        <Button onClick={onDone}>File another</Button>
      </Stack>
    </Stack>
  );
}
