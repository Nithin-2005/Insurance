import { Alert, Box, Card, CardContent, Chip, Skeleton, Stack, Typography, type ChipProps } from "@mui/material";
import type { FetchBaseQueryError } from "@reduxjs/toolkit/query";
import type { SerializedError } from "@reduxjs/toolkit";
import type { ReactNode } from "react";

export function PageHeader({ title, subtitle, action }: { title: string; subtitle?: string; action?: ReactNode }) {
  return (
    <Stack direction={{ xs: "column", sm: "row" }} justifyContent="space-between" alignItems={{ sm: "center" }} mb={3} gap={2}>
      <Box>
        <Typography variant="h5">{title}</Typography>
        {subtitle && <Typography color="text.secondary">{subtitle}</Typography>}
      </Box>
      {action}
    </Stack>
  );
}

export function StatCard({ label, value, hint, icon }: { label: string; value: ReactNode; hint?: string; icon?: ReactNode }) {
  return (
    <Card sx={{ height: "100%" }}>
      <CardContent>
        <Stack direction="row" justifyContent="space-between" alignItems="flex-start">
          <Box>
            <Typography variant="body2" color="text.secondary">{label}</Typography>
            <Typography variant="h5" mt={0.5}>{value ?? <Skeleton width={80} />}</Typography>
            {hint && <Typography variant="caption" color="text.secondary">{hint}</Typography>}
          </Box>
          {icon && <Box color="primary.main">{icon}</Box>}
        </Stack>
      </CardContent>
    </Card>
  );
}

const STATUS_COLOR: Record<string, ChipProps["color"]> = {
  active: "success", approved: "success", paid: "success", verified: "success", succeeded: "success", sent: "success",
  pending_payment: "warning", submitted: "info", under_review: "info", pending: "warning", issued: "warning",
  investigation: "error", rejected: "error", failed: "error", suspended: "error", lapsed: "error",
  cancelled: "default", withdrawn: "default", expired: "default", refunded: "default",
  low: "success", medium: "warning", high: "error",
};

export function StatusChip({ status, size = "small" }: { status: string | null | undefined; size?: ChipProps["size"] }) {
  if (!status) return null;
  return <Chip size={size} label={status.replace(/_/g, " ")} color={STATUS_COLOR[status] ?? "default"} variant="outlined" />;
}

export function ApiError({ error }: { error: FetchBaseQueryError | SerializedError | undefined }) {
  if (!error) return null;
  const data = "data" in error ? (error.data as { title?: string; detail?: unknown } | undefined) : undefined;
  const msg = data?.title ?? ("message" in error ? error.message : "Request failed");
  const detail = Array.isArray(data?.detail) ? (data!.detail as { msg: string }[]).map((d) => d.msg).join("; ") : undefined;
  return <Alert severity="error" sx={{ my: 1 }}>{msg}{detail ? ` — ${detail}` : ""}</Alert>;
}

export function Empty({ text }: { text: string }) {
  return <Typography color="text.secondary" py={3} textAlign="center">{text}</Typography>;
}
