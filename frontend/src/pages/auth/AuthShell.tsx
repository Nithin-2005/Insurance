import { Box, Card, CardContent, Stack, Typography } from "@mui/material";
import type { ReactNode } from "react";

export default function AuthShell({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  return (
    <Box minHeight="100vh" display="grid" gridTemplateColumns={{ xs: "1fr", md: "1fr 1fr" }}>
      <Box display={{ xs: "none", md: "flex" }} flexDirection="column" justifyContent="center" p={8}
        sx={{ background: "linear-gradient(135deg,#0B5FFF 0%,#00A389 100%)", color: "#fff" }}>
        <Typography variant="h3" fontWeight={800}>InsureFlow AI</Typography>
        <Typography variant="h6" mt={2} sx={{ opacity: 0.9, maxWidth: 440 }}>
          Buy cover, file claims and get AI-guided advice — grounded in your own policies.
        </Typography>
      </Box>
      <Stack justifyContent="center" alignItems="center" p={3}>
        <Card sx={{ width: "100%", maxWidth: 420 }}>
          <CardContent sx={{ p: 4 }}>
            <Typography variant="h5">{title}</Typography>
            <Typography color="text.secondary" mb={3}>{subtitle}</Typography>
            {children}
          </CardContent>
        </Card>
      </Stack>
    </Box>
  );
}
