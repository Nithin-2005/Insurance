import Add from "@mui/icons-material/Add";
import Delete from "@mui/icons-material/Delete";
import {
  Alert, Button, Card, CardActions, CardContent, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControlLabel, Grid2 as Grid, IconButton, MenuItem, Stack, Tab, Table, TableBody, TableCell, TableHead,
  TableRow, Tabs, TextField, Typography,
} from "@mui/material";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  useBuyPolicyMutation, useComparePoliciesQuery, useMyPoliciesQuery, usePolicyTypesQuery, useProfileQuery,
  useQuoteMutation, useSubmitKycMutation,
} from "../../api/endpoints";
import { ApiError, PageHeader, StatusChip } from "../../components/common";
import { date, inr } from "../../theme";
import type { Member, PolicyType } from "../../types";

function KycCard() {
  const [doc, setDoc] = useState({ doc_type: "pan", doc_number: "" });
  const [submit, { data, error, isLoading }] = useSubmitKycMutation();
  return (
    <Card sx={{ mb: 3 }}>
      <CardContent>
        <Typography variant="h6">Verify your identity (KYC)</Typography>
        <Typography variant="body2" color="text.secondary" mb={2}>Only the last 4 characters are stored in clear; the number is encrypted.</Typography>
        <ApiError error={error} />
        {data && <Alert severity={data.status === "rejected" ? "error" : "success"} sx={{ mb: 2 }}>KYC {data.status}</Alert>}
        <Stack direction={{ xs: "column", sm: "row" }} gap={2}>
          <TextField select label="Document" value={doc.doc_type} onChange={(e) => setDoc({ ...doc, doc_type: e.target.value })} sx={{ maxWidth: 220 }}>
            {["pan", "aadhaar", "passport", "driving_license"].map((d) => <MenuItem key={d} value={d}>{d.toUpperCase().replace("_", " ")}</MenuItem>)}
          </TextField>
          <TextField label="Document number" value={doc.doc_number} onChange={(e) => setDoc({ ...doc, doc_number: e.target.value.toUpperCase() })} />
          <Button variant="contained" disabled={isLoading || doc.doc_number.length < 6} onClick={() => void submit(doc)}>Submit</Button>
        </Stack>
      </CardContent>
    </Card>
  );
}

function BuyDialog({ product, onClose }: { product: PolicyType; onClose: () => void }) {
  const [si, setSi] = useState(product.min_sum_insured);
  const [freq, setFreq] = useState("annual");
  const [age, setAge] = useState(30);
  const [members, setMembers] = useState<Member[]>([{ name: "Self", relation: "self", age: 30 }]);
  const [quote, { data: q }] = useQuoteMutation();
  const [buy, { error, isLoading }] = useBuyPolicyMutation();
  const nav = useNavigate();
  const body = { policy_type_code: product.code, sum_insured: String(si), premium_frequency: freq, age, insured_members: members };

  return (
    <Dialog open onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle>Buy {product.name}</DialogTitle>
      <DialogContent>
        <Stack gap={2} mt={1}>
          <ApiError error={error} />
          <TextField label={`Sum insured (${inr(product.min_sum_insured)} – ${inr(product.max_sum_insured)})`} type="number" value={si} onChange={(e) => setSi(e.target.value)} />
          <Stack direction="row" gap={2}>
            <TextField select label="Premium frequency" value={freq} onChange={(e) => setFreq(e.target.value)}>
              {["annual", "quarterly", "monthly"].map((f) => <MenuItem key={f} value={f}>{f}</MenuItem>)}
            </TextField>
            <TextField label="Your age" type="number" value={age} onChange={(e) => setAge(Number(e.target.value))} />
          </Stack>
          {product.max_members > 1 && (
            <>
              <Typography variant="subtitle2">Insured members (max {product.max_members})</Typography>
              {members.map((m, i) => (
                <Stack key={i} direction="row" gap={1}>
                  <TextField label="Name" value={m.name} onChange={(e) => setMembers(members.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
                  <TextField select label="Relation" value={m.relation} sx={{ maxWidth: 140 }}
                    onChange={(e) => setMembers(members.map((x, j) => (j === i ? { ...x, relation: e.target.value as Member["relation"] } : x)))}>
                    {["self", "spouse", "child", "parent"].map((r) => <MenuItem key={r} value={r}>{r}</MenuItem>)}
                  </TextField>
                  <TextField label="Age" type="number" value={m.age} sx={{ maxWidth: 90 }}
                    onChange={(e) => setMembers(members.map((x, j) => (j === i ? { ...x, age: Number(e.target.value) } : x)))} />
                  <IconButton aria-label="remove member" onClick={() => setMembers(members.filter((_, j) => j !== i))} disabled={members.length === 1}><Delete /></IconButton>
                </Stack>
              ))}
              <Button startIcon={<Add />} disabled={members.length >= product.max_members}
                onClick={() => setMembers([...members, { name: "", relation: "child", age: 5 }])}>Add member</Button>
            </>
          )}
          <Button variant="outlined" onClick={() => void quote(body)}>Get quote</Button>
          {q && <Alert severity="info">Annual premium {inr(q.annual_premium)} (incl. GST) · {inr(q.instalment)} per {freq.replace("ly", "")} instalment</Alert>}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={isLoading}
          onClick={async () => { const r = await buy(body); if ("data" in r && r.data) nav("/payments"); }}>
          Buy &amp; pay
        </Button>
      </DialogActions>
    </Dialog>
  );
}

function Compare({ codes }: { codes: string[] }) {
  const { data = [] } = useComparePoliciesQuery(codes, { skip: codes.length < 2 });
  if (codes.length < 2) return <Typography color="text.secondary">Select at least two products from the catalogue to compare.</Typography>;
  const rows: [string, (p: PolicyType) => string][] = [
    ["Category", (p) => p.category], ["Entry age", (p) => `${p.min_age}–${p.max_age}`],
    ["Sum insured", (p) => `${inr(p.min_sum_insured)} – ${inr(p.max_sum_insured)}`], ["Members", (p) => String(p.max_members)],
    ["Indicative rate", (p) => `${inr(Number(p.rate_per_thousand) * 1000)} per ₹10L`],
    ["Benefits", (p) => p.benefits.map((b) => b.name + (b.waiting_period_days ? ` (${b.waiting_period_days}d wait)` : "")).join(" · ")],
  ];
  return (
    <Card><Table size="small">
      <TableHead><TableRow><TableCell /> {data.map((p) => <TableCell key={p.code}><b>{p.name}</b></TableCell>)}</TableRow></TableHead>
      <TableBody>{rows.map(([label, f]) => (
        <TableRow key={label}><TableCell sx={{ color: "text.secondary" }}>{label}</TableCell>{data.map((p) => <TableCell key={p.code}>{f(p)}</TableCell>)}</TableRow>
      ))}</TableBody>
    </Table></Card>
  );
}

export default function Policies() {
  const [tab, setTab] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const [buying, setBuying] = useState<PolicyType | null>(null);
  const { data: types = [] } = usePolicyTypesQuery();
  const { data: mine = [] } = useMyPoliciesQuery();
  const { data: me } = useProfileQuery();
  const nav = useNavigate();

  return (
    <>
      <PageHeader title="Policies" subtitle="Browse, compare and manage your cover" />
      {me && me.kyc_status !== "verified" && me.kyc_status !== "pending" && <KycCard />}
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
        <Tab label="Buy policy" /><Tab label={`Compare (${selected.length})`} /><Tab label={`My policies (${mine.length})`} />
      </Tabs>
      {tab === 0 && (
        <Grid container spacing={2}>
          {types.map((p) => (
            <Grid key={p.code} size={{ xs: 12, md: 6, lg: 4 }}>
              <Card sx={{ height: "100%", display: "flex", flexDirection: "column" }}>
                <CardContent sx={{ flex: 1 }}>
                  <Chip size="small" label={p.category.replace("_", " ")} sx={{ mb: 1 }} />
                  <Typography variant="h6">{p.name}</Typography>
                  <Typography variant="body2" color="text.secondary" my={1}>{p.description}</Typography>
                  <Typography variant="body2">Cover {inr(p.min_sum_insured)} – {inr(p.max_sum_insured)} · ages {p.min_age}–{p.max_age}</Typography>
                </CardContent>
                <CardActions sx={{ justifyContent: "space-between", px: 2, pb: 2 }}>
                  <FormControlLabel label="Compare" control={<Checkbox checked={selected.includes(p.code)}
                    onChange={(e) => setSelected(e.target.checked ? [...selected, p.code].slice(-4) : selected.filter((c) => c !== p.code))} />} />
                  <Button variant="contained" onClick={() => setBuying(p)} disabled={me?.kyc_status !== "verified"}>Buy</Button>
                </CardActions>
              </Card>
            </Grid>
          ))}
        </Grid>
      )}
      {tab === 1 && <Compare codes={selected} />}
      {tab === 2 && (
        <Card><Table>
          <TableHead><TableRow><TableCell>Policy</TableCell><TableCell>Product</TableCell><TableCell>Cover</TableCell><TableCell>Premium</TableCell><TableCell>Valid till</TableCell><TableCell>Status</TableCell></TableRow></TableHead>
          <TableBody>{mine.map((p) => (
            <TableRow key={p.id} hover onClick={() => nav(`/policies/${p.id}`)} sx={{ cursor: "pointer" }}>
              <TableCell>{p.policy_number}</TableCell><TableCell>{p.policy_type.name}</TableCell><TableCell>{inr(p.sum_insured)}</TableCell>
              <TableCell>{inr(p.premium_amount)} / {p.premium_frequency}</TableCell><TableCell>{date(p.end_date)}</TableCell><TableCell><StatusChip status={p.status} /></TableCell>
            </TableRow>
          ))}</TableBody>
        </Table></Card>
      )}
      {buying && <BuyDialog product={buying} onClose={() => setBuying(null)} />}
    </>
  );
}
