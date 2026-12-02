import { Card, CardContent, CardHeader, Grid2 as Grid, Tab, Table, TableBody, TableCell, TableRow, Tabs } from "@mui/material";
import { BarChart } from "@mui/x-charts/BarChart";
import { LineChart } from "@mui/x-charts/LineChart";
import { PieChart } from "@mui/x-charts/PieChart";
import { useState } from "react";
import { useAiMetricsQuery, useClaimStatsQuery, useEvalRunsQuery, useRevenueQuery } from "../../api/endpoints";
import { PageHeader } from "../../components/common";
import { inr } from "../../theme";

export default function Reports() {
  const [tab, setTab] = useState(0);
  const { data: rev } = useRevenueQuery();
  const { data: cl } = useClaimStatsQuery();
  const { data: ai } = useAiMetricsQuery();
  const { data: runs = [] } = useEvalRunsQuery();
  const months = rev?.revenue_by_month ?? [];
  const risk = runs[0]?.metrics?.risk;

  return (
    <>
      <PageHeader title="Reporting" />
      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}><Tab label="Revenue" /><Tab label="Claims" /><Tab label="Risk" /></Tabs>
      {tab === 0 && (
        <Card><CardHeader title="Revenue report" subheader={`Total ${inr(rev?.total_revenue)} · ${rev?.overdue_invoices ?? 0} overdue invoices`} />
          <CardContent>
            <LineChart height={320} xAxis={[{ scaleType: "point", data: months.map((m) => m.month) }]}
              series={[{ data: months.map((m) => Number(m.charge) - Number(m.refund)), label: "Net premium" },
                { data: months.map((m) => Number(m.payout)), label: "Claims paid" }]} />
          </CardContent></Card>
      )}
      {tab === 1 && (
        <Grid container spacing={2}>
          <Grid size={{ xs: 12, md: 6 }}><Card><CardHeader title="Claims by status" /><CardContent>
            <BarChart height={300} xAxis={[{ scaleType: "band", data: Object.keys(cl?.by_status ?? {}) }]} series={[{ data: Object.values(cl?.by_status ?? {}) }]} />
          </CardContent></Card></Grid>
          <Grid size={{ xs: 12, md: 6 }}><Card><CardHeader title="Claims by fraud band" /><CardContent>
            <PieChart height={300} series={[{ data: Object.entries(cl?.by_fraud_band ?? {}).map(([k, v], i) => ({ id: i, label: k || "unscored", value: v })) }]} />
          </CardContent></Card></Grid>
        </Grid>
      )}
      {tab === 2 && (
        <Card><CardHeader title="Risk model report" subheader="From the latest evaluation-harness run and live AI telemetry" />
          <Table><TableBody>
            {[["Risk band accuracy (synthetic personas)", risk ? `${(Number(risk.band_accuracy) * 100).toFixed(1)}%` : "—"],
              ["Fairness violations (protected attributes)", risk?.fairness_violations ?? "—"],
              ["Monotonicity violations", risk?.monotonicity_violations ?? "—"],
              ["Recommendations issued, by product", Object.entries(ai?.recommendations_by_product ?? {}).map(([k, v]) => `${k}: ${v}`).join(" · ") || "—"],
            ].map(([k, v]) => <TableRow key={String(k)}><TableCell>{k}</TableCell><TableCell align="right"><b>{String(v)}</b></TableCell></TableRow>)}
          </TableBody></Table></Card>
      )}
    </>
  );
}
