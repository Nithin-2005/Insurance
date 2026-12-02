import AutoAwesome from "@mui/icons-material/AutoAwesome";
import Description from "@mui/icons-material/Description";
import EventNote from "@mui/icons-material/EventNote";
import Shield from "@mui/icons-material/Shield";
import {
  Alert, Box, Button, Card, CardContent, CardHeader, Chip, Grid2 as Grid, LinearProgress, List, ListItem,
  ListItemText, Stack, Typography,
} from "@mui/material";
import { Link as RouterLink } from "react-router-dom";
import { useInvoicesQuery, useMyClaimsQuery, useMyPoliciesQuery, useProfileQuery, useRecommendQuery } from "../../api/endpoints";
import { Empty, PageHeader, StatCard, StatusChip } from "../../components/common";
import { date, inr } from "../../theme";

export default function Dashboard() {
  const { data: me } = useProfileQuery();
  const { data: policies = [] } = useMyPoliciesQuery();
  const { data: claims = [] } = useMyClaimsQuery();
  const { data: invoices = [] } = useInvoicesQuery();
  const { data: reco, isFetching: recoLoading } = useRecommendQuery();

  const active = policies.filter((p) => p.status === "active");
  const openClaims = claims.filter((c) => ["submitted", "under_review", "investigation"].includes(c.status));
  const due = invoices.filter((i) => i.status === "issued").sort((a, b) => a.due_date.localeCompare(b.due_date));

  return (
    <>
      <PageHeader title={`Hello${me ? `, ${me.full_name.split(" ")[0]}` : ""}`} subtitle="Your cover at a glance" />
      {me && me.kyc_status !== "verified" && (
        <Alert severity="warning" sx={{ mb: 3 }} action={<Button component={RouterLink} to="/policies" color="inherit">Complete KYC</Button>}>
          KYC verification is required before a policy can be issued.
        </Alert>
      )}
      <Grid container spacing={2} mb={3}>
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}><StatCard label="Active policies" value={active.length} icon={<Shield />} /></Grid>
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}>
          <StatCard label="Total cover" value={inr(active.reduce((s, p) => s + Number(p.sum_insured), 0))} icon={<Shield />} />
        </Grid>
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}><StatCard label="Open claims" value={openClaims.length} icon={<Description />} /></Grid>
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}>
          <StatCard label="Next premium due" value={due[0] ? inr(due[0].total) : "Nothing due"} hint={due[0] ? `on ${date(due[0].due_date)}` : undefined} icon={<EventNote />} />
        </Grid>
      </Grid>

      <Grid container spacing={2}>
        <Grid size={{ xs: 12, lg: 7 }}>
          <Card sx={{ mb: 2 }}>
            <CardHeader title="Your policies" action={<Button component={RouterLink} to="/policies">Buy cover</Button>} />
            <CardContent sx={{ pt: 0 }}>
              {policies.length === 0 ? <Empty text="No policies yet." /> : (
                <List disablePadding>
                  {policies.slice(0, 5).map((p) => (
                    <ListItem key={p.id} component={RouterLink} to={`/policies/${p.id}`} divider sx={{ color: "inherit" }}
                      secondaryAction={<StatusChip status={p.status} />}>
                      <ListItemText primary={p.policy_type.name} secondary={`${p.policy_number} · ${inr(p.sum_insured)} · renews ${date(p.end_date)}`} />
                    </ListItem>
                  ))}
                </List>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader title="Claim status" action={<Button component={RouterLink} to="/claims">File a claim</Button>} />
            <CardContent sx={{ pt: 0 }}>
              {claims.length === 0 ? <Empty text="No claims filed." /> : (
                <List disablePadding>
                  {claims.slice(0, 5).map((c) => (
                    <ListItem key={c.id} component={RouterLink} to={`/claims/${c.id}`} divider sx={{ color: "inherit" }}
                      secondaryAction={<StatusChip status={c.status} />}>
                      <ListItemText primary={`${c.claim_number} · ${c.claim_type.replace("_", " ")}`} secondary={`${inr(c.amount_claimed)} · filed ${date(c.created_at)}`} />
                    </ListItem>
                  ))}
                </List>
              )}
            </CardContent>
          </Card>
        </Grid>
        <Grid size={{ xs: 12, lg: 5 }}>
          <Card sx={{ background: "linear-gradient(160deg,#EEF4FF,#FFFFFF)" }}>
            <CardHeader avatar={<AutoAwesome color="primary" />} title="AI recommendations" subheader="Based on your profile, cover and claims history" />
            <CardContent sx={{ pt: 0 }}>
              {recoLoading && <LinearProgress />}
              {reco?.recommendations.length === 0 && <Empty text="You're well covered — no gaps found." />}
              {reco?.recommendations.map((r) => (
                <Box key={r.policy_code} p={2} mb={1.5} borderRadius={2} bgcolor="background.paper" border="1px solid #E3E8F0">
                  <Stack direction="row" justifyContent="space-between" alignItems="center">
                    <Typography fontWeight={600}>{r.policy_name}</Typography>
                    <Chip size="small" color="primary" label={`${Math.round(r.fit_score * 100)}% fit`} />
                  </Stack>
                  <Typography variant="body2" color="text.secondary" mt={0.5}>
                    Cover {inr(r.recommended_sum_insured)} · est. {inr(r.premium_estimate)}/yr
                  </Typography>
                  <Typography variant="body2" mt={1}>{r.rationale[0]}</Typography>
                </Box>
              ))}
              {reco && (
                <Typography variant="caption" color="text.secondary">
                  Your risk band: <StatusChip status={reco.risk.risk_band} /> · Estimates only; final premium shown at checkout.
                </Typography>
              )}
            </CardContent>
          </Card>
        </Grid>
      </Grid>
    </>
  );
}
