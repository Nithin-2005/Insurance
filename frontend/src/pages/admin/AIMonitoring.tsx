import CheckCircle from "@mui/icons-material/CheckCircle";
import ErrorIcon from "@mui/icons-material/Error";
import {
  Card, CardContent, CardHeader, Chip, Grid2 as Grid, LinearProgress, Stack, Table, TableBody, TableCell, TableHead,
  TableRow, Typography,
} from "@mui/material";
import { BarChart } from "@mui/x-charts/BarChart";
import { LineChart } from "@mui/x-charts/LineChart";
import { useAiMetricsQuery, useEvalRunsQuery } from "../../api/endpoints";
import { Empty, PageHeader, StatCard } from "../../components/common";

const pct = (v: unknown) => (typeof v === "number" ? `${(v * 100).toFixed(1)}%` : "—");

function Meter({ label, value, target, invert }: { label: string; value?: number; target: number; invert?: boolean }) {
  const ok = value == null ? true : invert ? value <= target : value >= target;
  return (
    <Stack mb={1.5}>
      <Stack direction="row" justifyContent="space-between" gap={1}><Typography variant="body2">{label}</Typography>
        <Typography variant="body2" fontWeight={700} color={ok ? "success.main" : "error.main"}>{pct(value)} <Typography component="span" variant="caption" color="text.secondary">({invert ? "≤" : "≥"} {pct(target)})</Typography></Typography></Stack>
      <LinearProgress variant="determinate" value={Math.min((value ?? 0) * 100, 100)} color={ok ? "success" : "error"} sx={{ height: 8, borderRadius: 4 }} />
    </Stack>
  );
}

export default function AIMonitoring() {
  const { data: m } = useAiMetricsQuery(undefined, { pollingInterval: 30000 });
  const { data: runs = [] } = useEvalRunsQuery();
  const last = runs[0]?.metrics;
  const trend = [...runs].reverse();

  return (
    <>
      <PageHeader title="AI monitoring" subtitle="Online telemetry from the assistant + offline evaluation-harness results" />
      <Grid container spacing={2} mb={2}>
        <Grid size={{ xs: 6, lg: 3 }}><StatCard label="Conversations (window)" value={m?.conversations} /></Grid>
        <Grid size={{ xs: 6, lg: 3 }}><StatCard label="Avg groundedness" value={pct(m?.avg_groundedness)} /></Grid>
        <Grid size={{ xs: 6, lg: 3 }}><StatCard label="Hallucination rate (blocked)" value={pct(m?.hallucination_rate)} /></Grid>
        <Grid size={{ xs: 6, lg: 3 }}><StatCard label="Latency p95" value={m?.latency_p95_ms != null ? `${Math.round(m.latency_p95_ms)} ms` : "—"} hint={`👍 ${pct(m?.thumbs_up_ratio)}`} /></Grid>
      </Grid>
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, lg: 4 }}>
          <Card sx={{ height: "100%" }}><CardHeader title="AI accuracy (latest harness run)" subheader={runs[0] ? `${runs[0].label} · ${new Date(runs[0].created_at).toLocaleString("en-IN")}` : undefined} />
            <CardContent>
              {!last ? <Empty text="No harness runs published yet." /> : <>
                <Meter label="Recommendation top-1 accuracy" value={last.recommendation?.top1_accuracy as number} target={0.9} />
                <Meter label="Risk band accuracy" value={last.risk?.band_accuracy as number} target={0.9} />
                <Meter label="Fraud precision" value={last.fraud?.precision as number} target={0.7} />
                <Meter label="Fraud recall" value={last.fraud?.recall as number} target={0.7} />
                <Meter label="Chat answer accuracy" value={last.chat?.answer_accuracy as number} target={0.9} />
                <Meter label="Context relevance" value={last.chat?.context_relevance_score as number} target={0.7} />
              </>}
            </CardContent></Card>
        </Grid>
        <Grid size={{ xs: 12, lg: 4 }}>
          <Card sx={{ height: "100%" }}><CardHeader title="Hallucination dashboard" />
            <CardContent>
              <Meter label="Harness hallucination rate" value={last?.chat?.hallucination_rate as number} target={0.02} invert />
              <Meter label="Groundedness" value={last?.chat?.groundedness_score as number} target={0.85} />
              <Meter label="Detector recall (fault injection)" value={last?.hallucination_detector?.recall as number} target={0.9} />
              <Typography variant="subtitle2" mt={2}>Live guardrail violations</Typography>
              <BarChart height={180} layout="horizontal" yAxis={[{ scaleType: "band", data: Object.keys(m?.guardrail_violations ?? {}) }]}
                series={[{ data: Object.values(m?.guardrail_violations ?? {}), color: "#D64545" }]} margin={{ left: 140 }} />
            </CardContent></Card>
        </Grid>
        <Grid size={{ xs: 12, lg: 4 }}>
          <Card sx={{ height: "100%" }}><CardHeader title="Recommendation scores" />
            <CardContent>
              <BarChart height={240} xAxis={[{ scaleType: "band", data: Object.keys(m?.recommendations_by_product ?? {}).map((k) => k.replace("_", " ")) }]}
                series={[{ data: Object.values(m?.recommendations_by_product ?? {}), label: "Times recommended (top-1)" }]} />
              <Typography variant="body2">Precision@3: <b>{pct(last?.recommendation?.precision_at_3)}</b> · Forbidden products: <b>{pct(last?.recommendation?.forbidden_product_rate)}</b></Typography>
            </CardContent></Card>
        </Grid>
        <Grid size={12}>
          <Card><CardHeader title="Test harness runs" subheader="Every PR + nightly live-model run; a failed gate blocks deployment" />
            <CardContent>
              {trend.length > 1 && <LineChart height={220} xAxis={[{ scaleType: "point", data: trend.map((r) => r.label.slice(0, 7)) }]}
                series={[{ data: trend.map((r) => Number(r.metrics.chat?.groundedness_score ?? 0)), label: "Groundedness" },
                  { data: trend.map((r) => Number(r.metrics.fraud?.recall ?? 0)), label: "Fraud recall" },
                  { data: trend.map((r) => Number(r.metrics.recommendation?.top1_accuracy ?? 0)), label: "Reco top-1" }]} />}
              <Table size="small">
                <TableHead><TableRow><TableCell>Run</TableCell><TableCell>Result</TableCell><TableCell>Failed scenarios</TableCell><TableCell>When</TableCell></TableRow></TableHead>
                <TableBody>{runs.map((r) => (
                  <TableRow key={r.id}>
                    <TableCell>{r.label}</TableCell>
                    <TableCell>{r.passed ? <Chip size="small" color="success" icon={<CheckCircle />} label="passed" /> : <Chip size="small" color="error" icon={<ErrorIcon />} label="failed" />}</TableCell>
                    <TableCell>{r.failures.slice(0, 3).map((f) => `${f.suite}:${f.case}`).join(", ") || "—"}{r.failures.length > 3 ? ` +${r.failures.length - 3}` : ""}</TableCell>
                    <TableCell>{new Date(r.created_at).toLocaleString("en-IN")}</TableCell>
                  </TableRow>
                ))}</TableBody>
              </Table>
            </CardContent></Card>
        </Grid>
      </Grid>
    </>
  );
}
