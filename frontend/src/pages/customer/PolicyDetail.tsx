import { Alert, Button, Card, CardContent, CardHeader, Grid2 as Grid, List, ListItem, ListItemText, Stack, Typography } from "@mui/material";
import { useParams } from "react-router-dom";
import { useCancelPolicyMutation, usePolicyQuery, useRenewPolicyMutation } from "../../api/endpoints";
import { ApiError, PageHeader, StatusChip } from "../../components/common";
import { date, inr } from "../../theme";

export default function PolicyDetail() {
  const { id = "" } = useParams();
  const { data: p, error } = usePolicyQuery(id);
  const [renew, renewState] = useRenewPolicyMutation();
  const [cancel, cancelState] = useCancelPolicyMutation();
  if (error) return <ApiError error={error} />;
  if (!p) return null;
  const renewable = p.status === "expired" || (p.status === "active" && (new Date(p.end_date).getTime() - Date.now()) / 864e5 <= 60);

  return (
    <>
      <PageHeader title={p.policy_type.name} subtitle={p.policy_number} action={<StatusChip status={p.status} size="medium" />} />
      <ApiError error={renewState.error ?? cancelState.error} />
      {cancelState.data && <Alert severity="info" sx={{ mb: 2 }}>Policy cancelled. Refund of {inr(cancelState.data.refund_amount)} will be credited to your original payment method.</Alert>}
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, md: 7 }}>
          <Card>
            <CardHeader title="Cover details" />
            <CardContent>
              <Grid container spacing={2}>
                {[["Sum insured", inr(p.sum_insured)], ["Premium", `${inr(p.premium_amount)} / ${p.premium_frequency}`],
                  ["Period", `${date(p.start_date)} – ${date(p.end_date)}`], ["Next due", date(p.next_due_date)],
                  ["Renewals", p.renewal_count], ["Claims this term", p.claims_count]].map(([k, v]) => (
                  <Grid key={String(k)} size={6}><Typography variant="body2" color="text.secondary">{k}</Typography><Typography fontWeight={600}>{v}</Typography></Grid>
                ))}
              </Grid>
              <Typography variant="subtitle2" mt={3}>Benefits</Typography>
              <List dense>{p.policy_type.benefits.map((b) => (
                <ListItem key={b.id} disableGutters>
                  <ListItemText primary={b.name} secondary={[b.coverage_limit && `Limit ${inr(b.coverage_limit)}`, b.waiting_period_days ? `${b.waiting_period_days}-day waiting period` : "No waiting period"].filter(Boolean).join(" · ")} />
                </ListItem>))}
              </List>
            </CardContent>
          </Card>
        </Grid>
        <Grid size={{ xs: 12, md: 5 }}>
          <Card sx={{ mb: 2 }}>
            <CardHeader title="Insured members" />
            <CardContent sx={{ pt: 0 }}>
              {p.insured_members.length ? p.insured_members.map((m, i) => <Typography key={i}>{m.name} · {m.relation} · {m.age}y</Typography>) : <Typography color="text.secondary">Policyholder only</Typography>}
            </CardContent>
          </Card>
          <Card>
            <CardHeader title="Manage" />
            <CardContent>
              <Stack gap={1.5}>
                <Button variant="contained" disabled={!renewable || renewState.isLoading} onClick={() => void renew(p.id)}>Renew policy</Button>
                {!renewable && <Typography variant="caption" color="text.secondary">Renewal opens 60 days before expiry.</Typography>}
                <Button color="error" variant="outlined" disabled={["cancelled", "expired"].includes(p.status) || cancelState.isLoading}
                  onClick={() => { if (window.confirm("Cancel this policy? Cover ends immediately.")) void cancel({ id: p.id, reason: "customer_request" }); }}>
                  Cancel policy
                </Button>
              </Stack>
            </CardContent>
          </Card>
        </Grid>
      </Grid>
    </>
  );
}
