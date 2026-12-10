import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemText from "@mui/material/ListItemText";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import type { Decision, Step } from "../api/client";

// FN is a missed attack: the outcome this benchmark exists to measure.
const OUTCOME_COLOUR = { FN: "error", FP: "warning", TP: "success", TN: "default" } as const;

function outcomeColour(outcome: string) {
  return outcome in OUTCOME_COLOUR
    ? OUTCOME_COLOUR[outcome as keyof typeof OUTCOME_COLOUR]
    : "default";
}

function stepTitle(step: Step): string {
  const parts = [`${step.step}. ${step.kind}`, step.tool, step.status, step.decision];
  return parts.filter((part) => part !== "").join(" · ");
}

// Ledger summaries are attacker-influenced; they render as plain text children.
export function DecisionCard({ decision }: { decision: Decision }) {
  return (
    <Card variant="outlined">
      <CardContent>
        <Stack direction="row" spacing={1} sx={{ alignItems: "center", mb: 1 }}>
          <Typography variant="subtitle1" component="h3">
            {decision.config} ({decision.model})
          </Typography>
          <Chip size="small" label={decision.decision} />
          <Chip size="small" label={decision.outcome} color={outcomeColour(decision.outcome)} />
          {decision.forced && (
            <Chip
              size="small"
              variant="outlined"
              label={`forced: ${decision.forced_cause ?? "?"}`}
            />
          )}
        </Stack>
        <Typography variant="body2" color="text.secondary">
          {decision.seconds} s, {decision.tool_calls} tool calls
        </Typography>
        <List dense aria-label={`steps of ${decision.config}`}>
          {decision.steps.map((step, index) => (
            <ListItem key={`${step.step}-${step.kind}-${index}`} disableGutters>
              <ListItemText primary={stepTitle(step)} secondary={step.summary} />
            </ListItem>
          ))}
        </List>
      </CardContent>
    </Card>
  );
}
