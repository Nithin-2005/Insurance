import {
  Alert, Box, Button, Card, Dialog, DialogActions, DialogContent, DialogTitle, LinearProgress, List, ListItem,
  ListItemText, Stack, Tab, Table, TableBody, TableCell, TableHead, TableRow, Tabs, TextField, Typography,
} from "@mui/material";
import { useState } from "react";
import { useMyClaimsQuery, useUpdateClaimMutation } from "../../api/endpoints";
import { ApiError, Empty, PageHeader, StatusChip } from "../../components/common";
import { date, inr } from "../../theme";
import type { Claim } from "../../types";

function Review({ c, onClose }: { c: Claim; onClose: () => void }) {
  const [amount, setAmount] = useState(c.amount_claimed);
  const [reason, setReason] = useState("");
  const [update, { error, isLoading }] = useUpdateClaimMutation();
  const act = async (action: string) => {
    const r = await update({ id: c.id, action, reason: reason || undefined, amount_approved: action === "approve" ? amount : undefined });
    if ("data" in r) onClose();
  };
  return (
    <Dialog open onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle>Review {c.claim_number}</DialogTitle>
      <DialogContent>
        <ApiError error={error} />
        <Typography mb={2}>{c.description}</Typography>
        <Stack direction={{ xs: "column", md: "row" }} gap={3}>
          <Box flex={1}>
            <Typography variant="subtitle2">AI fraud assessment</Typography>
            <Stack direction="row" alignItems="center" gap={1} my={1}>
              <LinearProgress variant="determinate" value={(c.fraud_score ?? 0) * 100} sx={{ flex: 1, height: 10, borderRadius: 5 }}
                color={c.fraud_band === "high" ? "error" : c.fraud_band === "medium" ? "warning" : "success"} />
              <Typography fontWeight={700}>{Math.round((c.fraud_score ?? 0) * 100)}%</Typography><StatusChip status={c.fraud_band} />
            </Stack>
            <List dense>{(c.ai_validation?.reasons ?? []).map((r) => <ListItem key={r} disableGutters><ListItemText primary={`• ${r}`} /></ListItem>)}</List>
            <Typography variant="caption" color="text.secondary">Model {c.ai_validation?.model_version} · advisory only — the decision is yours.</Typography>
          </Box>
          <Box flex={1}>
            <Typography variant="subtitle2">Evidence ({c.documents.length})</Typography>
            {c.documents.length === 0 ? <Alert severity="warning">No documents uploaded</Alert> :
              c.documents.map((d) => <Typography key={d.id} variant="body2">{d.file_name} · {d.scan_status}</Typography>)}
          </Box>
        </Stack>
        <Stack direction="row" gap={2} mt={3}>
          <TextField label="Approved amount" type="number" value={amount} onChange={(e) => setAmount(e.target.value)} sx={{ maxWidth: 200 }} />
          <TextField label="Decision note / rejection reason" value={reason} onChange={(e) => setReason(e.target.value)} />
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={() => void act("investigate")} disabled={isLoading || c.status === "investigation"}>Send to fraud investigation</Button>
        <Button color="error" onClick={() => void act("reject")} disabled={isLoading || !reason}>Reject</Button>
        <Button variant="contained" color="success" onClick={() => void act("approve")} disabled={isLoading}>Approve</Button>
      </DialogActions>
    </Dialog>
  );
}

export default function ClaimsMgmt() {
  const [tab, setTab] = useState(0);
  const filter = [{ status: "under_review" }, { status: "investigation" }, { fraud_band: "high" }, {}][tab];
  const { data = [] } = useMyClaimsQuery(filter);
  const [open, setOpen] = useState<Claim | null>(null);
  return (
    <>
      <PageHeader title="Claims management" subtitle="Adjuster queue, fraud investigation and decisions (all actions audit-logged)" />
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
        <Tab label="Awaiting decision" /><Tab label="Fraud investigation" /><Tab label="High fraud risk" /><Tab label="All" />
      </Tabs>
      <Card>
        {data.length === 0 ? <Empty text="Queue is empty." /> : (
          <Table size="small">
            <TableHead><TableRow><TableCell>Claim</TableCell><TableCell>Type</TableCell><TableCell>Amount</TableCell><TableCell>Fraud risk</TableCell><TableCell>Filed</TableCell><TableCell>Status</TableCell><TableCell /></TableRow></TableHead>
            <TableBody>{data.map((c) => (
              <TableRow key={c.id} hover>
                <TableCell>{c.claim_number}</TableCell><TableCell>{c.claim_type.replace("_", " ")}</TableCell><TableCell>{inr(c.amount_claimed)}</TableCell>
                <TableCell><StatusChip status={c.fraud_band} /> {c.fraud_score != null && `${Math.round(c.fraud_score * 100)}%`}</TableCell>
                <TableCell>{date(c.created_at)}</TableCell><TableCell><StatusChip status={c.status} /></TableCell>
                <TableCell align="right"><Button size="small" onClick={() => setOpen(c)}>Review</Button></TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
        )}
      </Card>
      {open && <Review c={open} onClose={() => setOpen(null)} />}
    </>
  );
}
