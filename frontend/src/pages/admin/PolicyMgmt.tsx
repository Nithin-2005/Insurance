import Add from "@mui/icons-material/Add";
import {
  Button, Card, Dialog, DialogActions, DialogContent, DialogTitle, Grid2 as Grid, MenuItem, Switch, Table, TableBody,
  TableCell, TableHead, TableRow, TextField,
} from "@mui/material";
import { useState } from "react";
import { useCreatePolicyTypeMutation, usePolicyTypesQuery, useRetirePolicyTypeMutation, useUpdatePolicyTypeMutation } from "../../api/endpoints";
import { ApiError, PageHeader } from "../../components/common";
import { inr } from "../../theme";
import type { PolicyType } from "../../types";

const EMPTY = { code: "", name: "", category: "health", description: "", rate_per_thousand: "5", min_age: 18, max_age: 65,
  min_sum_insured: "300000", max_sum_insured: "2500000", term_months: 12, max_members: 1 };

function Editor({ initial, onClose }: { initial: PolicyType | null; onClose: () => void }) {
  const [f, setF] = useState<Record<string, string | number>>(initial
    ? { name: initial.name, description: initial.description, rate_per_thousand: initial.rate_per_thousand, max_sum_insured: initial.max_sum_insured }
    : EMPTY);
  const [create, c] = useCreatePolicyTypeMutation();
  const [update, u] = useUpdatePolicyTypeMutation();
  const field = (k: string, label: string, type = "text") => (
    <TextField label={label} type={type} value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: type === "number" ? Number(e.target.value) : e.target.value })} />
  );
  const save = async () => {
    const r = initial ? await update({ id: initial.id, ...f }) : await create(f);
    if ("data" in r) onClose();
  };
  return (
    <Dialog open onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle>{initial ? `Update ${initial.name}` : "Create policy product"}</DialogTitle>
      <DialogContent>
        <ApiError error={c.error ?? u.error} />
        <Grid container spacing={2} mt={0.5}>
          {!initial && <Grid size={4}>{field("code", "Code (e.g. CRITICAL_CARE)")}</Grid>}
          <Grid size={initial ? 12 : 8}>{field("name", "Name")}</Grid>
          {!initial && <Grid size={4}><TextField select label="Category" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>
            {["health", "life", "motor", "home", "travel", "group_health"].map((c) => <MenuItem key={c} value={c}>{c}</MenuItem>)}</TextField></Grid>}
          <Grid size={12}><TextField label="Description" multiline minRows={2} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Grid>
          <Grid size={4}>{field("rate_per_thousand", "Rate per ₹1,000 SI")}</Grid>
          {!initial && <><Grid size={4}>{field("min_sum_insured", "Min sum insured")}</Grid></>}
          <Grid size={4}>{field("max_sum_insured", "Max sum insured")}</Grid>
          {!initial && <>
            <Grid size={3}>{field("min_age", "Min age", "number")}</Grid><Grid size={3}>{field("max_age", "Max age", "number")}</Grid>
            <Grid size={3}>{field("term_months", "Term (months)", "number")}</Grid><Grid size={3}>{field("max_members", "Max members", "number")}</Grid>
          </>}
        </Grid>
      </DialogContent>
      <DialogActions><Button onClick={onClose}>Cancel</Button><Button variant="contained" onClick={() => void save()}>Save</Button></DialogActions>
    </Dialog>
  );
}

export default function PolicyMgmt() {
  const { data = [] } = usePolicyTypesQuery();
  const [editing, setEditing] = useState<PolicyType | null | "new">(null);
  const [retire, r] = useRetirePolicyTypeMutation();
  return (
    <>
      <PageHeader title="Policy management" subtitle="Product catalogue · changes also trigger a knowledge-base update for the AI assistant"
        action={<Button variant="contained" startIcon={<Add />} onClick={() => setEditing("new")}>Create policy</Button>} />
      <ApiError error={r.error} />
      <Card>
        <Table>
          <TableHead><TableRow><TableCell>Code</TableCell><TableCell>Name</TableCell><TableCell>Category</TableCell><TableCell>Sum insured</TableCell><TableCell>Rate/₹1k</TableCell><TableCell>Active</TableCell><TableCell /></TableRow></TableHead>
          <TableBody>{data.map((p) => (
            <TableRow key={p.id}>
              <TableCell>{p.code}</TableCell><TableCell>{p.name}</TableCell><TableCell>{p.category}</TableCell>
              <TableCell>{inr(p.min_sum_insured)} – {inr(p.max_sum_insured)}</TableCell><TableCell>{p.rate_per_thousand}</TableCell>
              <TableCell><Switch checked={p.is_active} disabled size="small" /></TableCell>
              <TableCell align="right">
                <Button size="small" onClick={() => setEditing(p)}>Update</Button>
                <Button size="small" color="error" onClick={() => { if (window.confirm(`Retire ${p.name}? Existing policies are unaffected.`)) void retire(p.id); }}>Delete</Button>
              </TableCell>
            </TableRow>
          ))}</TableBody>
        </Table>
      </Card>
      {editing && <Editor initial={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
    </>
  );
}
