import { Alert, Box, Button, Card, CardContent, CardHeader, Grid2 as Grid, List, ListItem, ListItemText, Stack, Typography } from "@mui/material";
import { useParams } from "react-router-dom";
import { useClaimQuery, useUpdateClaimMutation } from "../../api/endpoints";
import { ApiError, PageHeader, StatusChip } from "../../components/common";
import { date, inr } from "../../theme";
import { EvidenceUpload } from "./Claims";

export default function ClaimDetail() {
  const { id = "" } = useParams();
  const { data: c, error } = useClaimQuery(id, { pollingInterval: 15000 });   // live status tracking
  const [update, upd] = useUpdateClaimMutation();
  if (error) return <ApiError error={error} />;
  if (!c) return null;
  const open = ["submitted", "under_review", "investigation"].includes(c.status);

  return (
    <>
      <PageHeader title={`Claim ${c.claim_number}`} subtitle={`${c.claim_type.replace("_", " ")} · incident on ${date(c.incident_date)}`}
        action={<StatusChip status={c.status} size="medium" />} />
      {c.decision_reason && <Alert severity={c.status === "rejected" ? "error" : "info"} sx={{ mb: 2 }}>{c.decision_reason}</Alert>}
      <ApiError error={upd.error} />
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, md: 5 }}>
          <Card sx={{ mb: 2 }}>
            <CardHeader title="Timeline" />
            <CardContent sx={{ pt: 0 }}>
              {c.events.map((e, i) => (
                <Stack key={i} direction="row" gap={2} pb={2}>
                  <Box mt={0.5} width={12} height={12} borderRadius="50%" bgcolor={i === c.events.length - 1 ? "primary.main" : "grey.400"} flexShrink={0} />
                  <Box>
                    <Typography fontWeight={600} textTransform="capitalize">{e.to_status.replace("_", " ")}</Typography>
                    <Typography variant="body2" color="text.secondary">{new Date(e.created_at).toLocaleString("en-IN")} · {e.actor_type}</Typography>
                    {e.note && <Typography variant="body2">{e.note}</Typography>}
                  </Box>
                </Stack>
              ))}
            </CardContent>
          </Card>
        </Grid>
        <Grid size={{ xs: 12, md: 7 }}>
          <Card sx={{ mb: 2 }}>
            <CardHeader title="Details" />
            <CardContent sx={{ pt: 0 }}>
              <Typography>{c.description}</Typography>
              <Stack direction="row" gap={4} mt={2}>
                <Box><Typography variant="body2" color="text.secondary">Claimed</Typography><Typography fontWeight={600}>{inr(c.amount_claimed)}</Typography></Box>
                <Box><Typography variant="body2" color="text.secondary">Approved</Typography><Typography fontWeight={600}>{inr(c.amount_approved)}</Typography></Box>
              </Stack>
            </CardContent>
          </Card>
          <Card>
            <CardHeader title={`Evidence (${c.documents.length})`} />
            <CardContent sx={{ pt: 0 }}>
              <List dense>{c.documents.map((d) => (
                <ListItem key={d.id} disableGutters secondaryAction={<StatusChip status={d.scan_status === "pending" ? "scanning" : d.scan_status} />}>
                  <ListItemText primary={d.file_name} secondary={`${d.doc_type.replace("_", " ")} · ${(d.size_bytes / 1024).toFixed(0)} KB`} />
                </ListItem>))}
              </List>
              {open && <EvidenceUpload claimId={c.id} />}
              {open && <Button color="inherit" sx={{ mt: 2 }} onClick={() => void update({ id: c.id, action: "withdraw", reason: "Withdrawn by customer" })}>Withdraw claim</Button>}
            </CardContent>
          </Card>
        </Grid>
      </Grid>
    </>
  );
}
