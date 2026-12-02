import Download from "@mui/icons-material/Download";
import {
  Alert, Button, Card, CardHeader, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, Radio,
  RadioGroup, Table, TableBody, TableCell, TableHead, TableRow, Typography,
} from "@mui/material";
import { useState } from "react";
import { useInvoicesQuery, usePaymentsQuery, usePayMutation } from "../../api/endpoints";
import { useAppSelector } from "../../app/store";
import { ApiError, Empty, PageHeader, StatusChip } from "../../components/common";
import { date, inr } from "../../theme";
import type { Invoice } from "../../types";

/** Invoice PDFs are fetched with the bearer token, then saved via an object URL (no token in URLs). */
function useDownload() {
  const token = useAppSelector((s) => s.auth.accessToken);
  return async (inv: Invoice) => {
    const r = await fetch(`/api/payments/invoice/${inv.id}?format=pdf`, { headers: { Authorization: `Bearer ${token}` } });
    const url = URL.createObjectURL(await r.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: `${inv.invoice_number}.pdf` });
    a.click();
    URL.revokeObjectURL(url);
  };
}

function PayDialog({ inv, onClose }: { inv: Invoice; onClose: () => void }) {
  const [method, setMethod] = useState("upi");
  // One key per checkout attempt: retries/double-clicks can never double-charge.
  const [key] = useState(() => crypto.randomUUID());
  const [pay, { data, error, isLoading }] = usePayMutation();
  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
      <DialogTitle>Pay {inr(inv.total)}</DialogTitle>
      <DialogContent>
        <Typography variant="body2" color="text.secondary" mb={2}>{inv.description} · {inv.invoice_number}</Typography>
        <ApiError error={error} />
        {data && <Alert severity={data.status === "succeeded" ? "success" : "error"}>{data.status === "succeeded" ? `Payment ${data.payment_ref} successful` : `Payment failed: ${data.failure_reason}`}</Alert>}
        {!data && (
          <RadioGroup value={method} onChange={(e) => setMethod(e.target.value)}>
            {[["upi", "UPI"], ["card", "Debit / credit card"], ["netbanking", "Net banking"], ["autodebit", "UPI AutoPay mandate"]].map(([v, l]) => (
              <FormControlLabel key={v} value={v} control={<Radio />} label={l} />
            ))}
          </RadioGroup>
        )}
        <Typography variant="caption" color="text.secondary">Card/UPI details are entered in the payment gateway's secure fields and never reach InsureFlow servers.</Typography>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{data ? "Close" : "Cancel"}</Button>
        {!data && <Button variant="contained" disabled={isLoading}
          onClick={() => void pay({ invoice_id: inv.id, method, payment_token: `tok_${method}_${key.slice(0, 8)}`, idempotencyKey: key })}>Pay now</Button>}
      </DialogActions>
    </Dialog>
  );
}

export default function Payments() {
  const { data: invoices = [] } = useInvoicesQuery();
  const { data: payments = [] } = usePaymentsQuery();
  const [paying, setPaying] = useState<Invoice | null>(null);
  const download = useDownload();
  const due = invoices.filter((i) => i.status === "issued");

  return (
    <>
      <PageHeader title="Payments" subtitle="Pay premiums, download invoices and see your history" />
      <Card sx={{ mb: 2 }}>
        <CardHeader title="Premiums due" />
        {due.length === 0 ? <Empty text="Nothing due. You're all caught up." /> : (
          <Table>
            <TableHead><TableRow><TableCell>Invoice</TableCell><TableCell>Policy</TableCell><TableCell>Due</TableCell><TableCell align="right">Amount</TableCell><TableCell /></TableRow></TableHead>
            <TableBody>{due.map((i) => (
              <TableRow key={i.id}>
                <TableCell>{i.invoice_number}</TableCell><TableCell>{i.policy_number}</TableCell>
                <TableCell>{date(i.due_date)} {new Date(i.due_date) < new Date() && <StatusChip status="overdue" />}</TableCell>
                <TableCell align="right">{inr(i.total)}</TableCell>
                <TableCell align="right"><Button variant="contained" onClick={() => setPaying(i)}>Pay premium</Button></TableCell>
              </TableRow>
            ))}</TableBody>
          </Table>
        )}
      </Card>
      <Card sx={{ mb: 2 }}>
        <CardHeader title="Invoices" />
        <Table size="small">
          <TableHead><TableRow><TableCell>Invoice</TableCell><TableCell>Description</TableCell><TableCell>GST</TableCell><TableCell>Total</TableCell><TableCell>Status</TableCell><TableCell /></TableRow></TableHead>
          <TableBody>{invoices.map((i) => (
            <TableRow key={i.id}>
              <TableCell>{i.invoice_number}</TableCell><TableCell>{i.description}</TableCell><TableCell>{inr(i.tax)}</TableCell>
              <TableCell>{inr(i.total)}</TableCell><TableCell><StatusChip status={i.status} /></TableCell>
              <TableCell align="right"><Button size="small" startIcon={<Download />} onClick={() => void download(i)}>Download</Button></TableCell>
            </TableRow>
          ))}</TableBody>
        </Table>
      </Card>
      <Card>
        <CardHeader title="Payment history" />
        {payments.length === 0 ? <Empty text="No payments yet." /> : (
          <Table size="small">
            <TableHead><TableRow><TableCell>Reference</TableCell><TableCell>Method</TableCell><TableCell>Amount</TableCell><TableCell>Date</TableCell><TableCell>Status</TableCell></TableRow></TableHead>
            <TableBody>{payments.map((p) => (
              <TableRow key={p.id}><TableCell>{p.payment_ref}</TableCell><TableCell>{p.method}</TableCell><TableCell>{inr(p.amount)}</TableCell>
                <TableCell>{date(p.paid_at ?? p.created_at)}</TableCell><TableCell><StatusChip status={p.status} /></TableCell></TableRow>
            ))}</TableBody>
          </Table>
        )}
      </Card>
      {paying && <PayDialog inv={paying} onClose={() => setPaying(null)} />}
    </>
  );
}
