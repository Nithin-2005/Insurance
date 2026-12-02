import { Button, Card, CardHeader, MenuItem, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField } from "@mui/material";
import { useState } from "react";
import { useAdminUsersQuery, useDecideKycMutation, usePendingKycQuery, useSetUserStatusMutation } from "../../api/endpoints";
import { ApiError, Empty, PageHeader, StatusChip } from "../../components/common";
import { date } from "../../theme";

export default function Users() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const { data: users = [] } = useAdminUsersQuery({ q: q || undefined, status_: status || undefined });
  const { data: kyc = [] } = usePendingKycQuery();
  const [decide, kycState] = useDecideKycMutation();
  const [setUserStatus, statusState] = useSetUserStatusMutation();

  return (
    <>
      <PageHeader title="User management" subtitle="Privileged actions require an MFA-backed session and are audit-logged" />
      <ApiError error={kycState.error ?? statusState.error} />
      <Card sx={{ mb: 2 }}>
        <CardHeader title={`Approve KYC (${kyc.length} pending)`} />
        {kyc.length === 0 ? <Empty text="KYC queue is empty." /> : (
          <Table size="small">
            <TableHead><TableRow><TableCell>Document</TableCell><TableCell>Number</TableCell><TableCell>Auto-check score</TableCell><TableCell /></TableRow></TableHead>
            <TableBody>{kyc.map((k) => (
              <TableRow key={k.id}>
                <TableCell>{k.doc_type.toUpperCase()}</TableCell><TableCell>••••{k.doc_number_last4}</TableCell>
                <TableCell><StatusChip status={k.auto_check_score >= 80 ? "low" : k.auto_check_score >= 40 ? "medium" : "high"} /> {k.auto_check_score}</TableCell>
                <TableCell align="right">
                  <Button size="small" color="success" onClick={() => void decide({ id: k.id, approve: true })}>Approve</Button>
                  <Button size="small" color="error" onClick={() => { const reason = window.prompt("Rejection reason"); if (reason) void decide({ id: k.id, approve: false, reason }); }}>Reject</Button>
                </TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
        )}
      </Card>
      <Card>
        <CardHeader title="View users" action={
          <Stack direction="row" gap={1}>
            <TextField placeholder="Search name or email" value={q} onChange={(e) => setQ(e.target.value)} sx={{ width: 240 }} />
            <TextField select value={status} onChange={(e) => setStatus(e.target.value)} sx={{ width: 160 }} slotProps={{ select: { displayEmpty: true } }}>
              <MenuItem value="">All statuses</MenuItem>
              {["pending_kyc", "active", "suspended", "closed"].map((s) => <MenuItem key={s} value={s}>{s.replace("_", " ")}</MenuItem>)}
            </TextField>
          </Stack>} />
        <Table size="small">
          <TableHead><TableRow><TableCell>Name</TableCell><TableCell>Email</TableCell><TableCell>Type</TableCell><TableCell>KYC</TableCell><TableCell>Status</TableCell><TableCell>Joined</TableCell><TableCell /></TableRow></TableHead>
          <TableBody>{users.map((u) => (
            <TableRow key={u.id}>
              <TableCell>{u.full_name}</TableCell><TableCell>{u.email}</TableCell><TableCell>{u.customer_type}</TableCell>
              <TableCell><StatusChip status={u.kyc_status} /></TableCell><TableCell><StatusChip status={u.status} /></TableCell><TableCell>{date(u.created_at)}</TableCell>
              <TableCell align="right">
                {u.status !== "suspended"
                  ? <Button size="small" color="error" onClick={() => { const reason = window.prompt("Reason for suspension"); if (reason) void setUserStatus({ id: u.id, status: "suspended", reason }); }}>Suspend</Button>
                  : <Button size="small" onClick={() => void setUserStatus({ id: u.id, status: "active", reason: "Reinstated by admin" })}>Reinstate</Button>}
              </TableCell>
            </TableRow>
          ))}</TableBody>
        </Table>
      </Card>
    </>
  );
}
