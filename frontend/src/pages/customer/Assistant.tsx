import Send from "@mui/icons-material/Send";
import SmartToy from "@mui/icons-material/SmartToy";
import SupportAgent from "@mui/icons-material/SupportAgent";
import ThumbDownOutlined from "@mui/icons-material/ThumbDownOutlined";
import ThumbUpOutlined from "@mui/icons-material/ThumbUpOutlined";
import { Avatar, Box, Card, Chip, IconButton, LinearProgress, Paper, Stack, TextField, Tooltip, Typography } from "@mui/material";
import { useEffect, useRef, useState } from "react";
import { useChatFeedbackMutation, useChatMutation } from "../../api/endpoints";
import { PageHeader } from "../../components/common";

type Msg = { role: "user" | "assistant"; text: string; citations?: string[]; id?: string; escalate?: boolean };
const STARTERS = ["Suggest policy for my family", "What is my claim status?", "What premium is due this month?",
  "What is the waiting period for pre-existing diseases?"];

const docLabel = (src: string) => src.split("/").pop()!.replace(".md", "").replace(/_/g, " ");

export default function Assistant() {
  const [msgs, setMsgs] = useState<Msg[]>([{ role: "assistant", text: "Hi! I can explain your policies, check claims and premiums, and suggest cover. How can I help?" }]);
  const [input, setInput] = useState("");
  const [conversationId, setConversationId] = useState<string>();
  const [suggestions, setSuggestions] = useState<string[]>(STARTERS);
  const [chat, { isLoading }] = useChatMutation();
  const [feedback] = useChatFeedbackMutation();
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth" }); // braces: newer browsers return a Promise here
  }, [msgs]);

  const send = async (text: string) => {
    if (!text.trim()) return;
    setMsgs((m) => [...m, { role: "user", text }]);
    setInput("");
    const r = await chat({ message: text, conversation_id: conversationId });
    if ("data" in r && r.data) {
      setConversationId(r.data.conversation_id);
      setSuggestions(r.data.suggestions.length ? r.data.suggestions : STARTERS);
      setMsgs((m) => [...m, { role: "assistant", text: r.data!.answer, citations: r.data!.citations, id: r.data!.message_id, escalate: r.data!.escalate }]);
    } else {
      setMsgs((m) => [...m, { role: "assistant", text: "Sorry, I couldn't reach the assistant. Please try again." }]);
    }
  };

  return (
    <>
      <PageHeader title="AI Assistant" subtitle="Answers are grounded in your account and InsureFlow policy documents" />
      <Card sx={{ display: "flex", flexDirection: "column", height: "calc(100vh - 220px)", minHeight: 480 }}>
        <Box flex={1} overflow="auto" p={3} role="log" aria-live="polite">
          {msgs.map((m, i) => (
            <Stack key={i} direction={m.role === "user" ? "row-reverse" : "row"} gap={1.5} mb={2} alignItems="flex-start">
              <Avatar sx={{ bgcolor: m.role === "user" ? "grey.300" : "primary.main", width: 32, height: 32 }}>
                {m.role === "user" ? "You"[0] : <SmartToy fontSize="small" />}
              </Avatar>
              <Box maxWidth="75%">
                <Paper elevation={0} sx={{ p: 1.5, bgcolor: m.role === "user" ? "primary.main" : "#F1F4F9", color: m.role === "user" ? "#fff" : "inherit", borderRadius: 3 }}>
                  <Typography whiteSpace="pre-wrap">{m.text}</Typography>
                </Paper>
                {!!m.citations?.length && (
                  <Stack direction="row" gap={0.5} mt={0.5} flexWrap="wrap">
                    {m.citations.map((c) => <Chip key={c} size="small" variant="outlined" label={`📄 ${docLabel(c)}`} />)}
                  </Stack>
                )}
                {m.escalate && <Chip size="small" color="warning" icon={<SupportAgent />} label="Handed to a human agent" sx={{ mt: 0.5 }} />}
                {m.id && (
                  <Stack direction="row">
                    <Tooltip title="Helpful"><IconButton size="small" aria-label="helpful" onClick={() => void feedback({ message_id: m.id!, rating: 1 })}><ThumbUpOutlined fontSize="inherit" /></IconButton></Tooltip>
                    <Tooltip title="Not helpful"><IconButton size="small" aria-label="not helpful" onClick={() => void feedback({ message_id: m.id!, rating: -1 })}><ThumbDownOutlined fontSize="inherit" /></IconButton></Tooltip>
                  </Stack>
                )}
              </Box>
            </Stack>
          ))}
          <div ref={end} />
        </Box>
        {isLoading && <LinearProgress />}
        <Box p={2} borderTop="1px solid #E3E8F0">
          <Stack direction="row" gap={1} mb={1.5} flexWrap="wrap">
            {suggestions.map((s) => <Chip key={s} label={s} onClick={() => void send(s)} clickable />)}
          </Stack>
          <Stack direction="row" gap={1} component="form" onSubmit={(e) => { e.preventDefault(); void send(input); }}>
            <TextField placeholder="Ask about your policies, claims or premiums…" value={input} onChange={(e) => setInput(e.target.value)}
              slotProps={{ htmlInput: { maxLength: 2000, "aria-label": "message" } }} />
            <IconButton type="submit" color="primary" disabled={isLoading || !input.trim()} aria-label="send"><Send /></IconButton>
          </Stack>
        </Box>
      </Card>
    </>
  );
}
