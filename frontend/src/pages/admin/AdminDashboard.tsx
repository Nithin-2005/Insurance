import CurrencyRupee from "@mui/icons-material/CurrencyRupee";
import Description from "@mui/icons-material/Description";
import People from "@mui/icons-material/People";
import Policy from "@mui/icons-material/Policy";
import { Card, CardContent, CardHeader, Grid2 as Grid } from "@mui/material";
import { BarChart } from "@mui/x-charts/BarChart";
import { PieChart } from "@mui/x-charts/PieChart";
import { useClaimStatsQuery, usePolicyStatsQuery, useRevenueQuery, useUserStatsQuery } from "../../api/endpoints";
import { PageHeader, StatCard } from "../../components/common";
import { inr } from "../../theme";

export default function AdminDashboard() {
  const { data: u } = useUserStatsQuery();
  const { data: p } = usePolicyStatsQuery();
  const { data: c } = useClaimStatsQuery();
  const { data: r } = useRevenueQuery();
  const months = r?.revenue_by_month ?? [];

  return (
    <>
      <PageHeader title="Admin dashboard" subtitle="Aggregated live from user, policy, claims and payment services" />
      <Grid container spacing={2} mb={3}>
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}><StatCard label="Total customers" value={u?.total_customers} hint={`${u?.pending_kyc ?? 0} KYC pending`} icon={<People />} /></Grid>
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}><StatCard label="Total policies" value={p?.total_policies} hint={`${p?.renewals_due_30d ?? 0} renewals due in 30d`} icon={<Policy />} /></Grid>
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}><StatCard label="Claims pending" value={c?.pending} hint={`${c?.by_fraud_band?.high ?? 0} high fraud risk`} icon={<Description />} /></Grid>
        <Grid size={{ xs: 12, sm: 6, lg: 3 }}><StatCard label="Revenue (6 mo)" value={r ? inr(r.total_revenue) : undefined} hint={`GWP ${inr(p?.gross_written_premium)}`} icon={<CurrencyRupee />} /></Grid>
      </Grid>
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, lg: 8 }}>
          <Card>
            <CardHeader title="Revenue analytics" subheader="Premium collected vs refunds and claim payouts" />
            <CardContent>
              <BarChart height={300} xAxis={[{ scaleType: "band", data: months.map((m) => m.month) }]}
                series={[{ data: months.map((m) => Number(m.charge)), label: "Premiums", color: "#0B5FFF" },
                  { data: months.map((m) => Number(m.payout)), label: "Claim payouts", color: "#E8A317" },
                  { data: months.map((m) => Number(m.refund)), label: "Refunds", color: "#9AA5B1" }]} />
            </CardContent>
          </Card>
        </Grid>
        <Grid size={{ xs: 12, lg: 4 }}>
          <Card sx={{ height: "100%" }}>
            <CardHeader title="Policies by line of business" />
            <CardContent>
              <PieChart height={280} series={[{ innerRadius: 50, data: Object.entries(p?.by_category ?? {}).map(([k, v], i) => ({ id: i, label: k.replace("_", " "), value: v })) }]} />
            </CardContent>
          </Card>
        </Grid>
      </Grid>
    </>
  );
}
