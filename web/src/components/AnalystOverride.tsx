import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Typography from "@mui/material/Typography";
import { useState } from "react";

export type Verdict = "escalate" | "dismiss";

export const overrideKey = (experimentId: string, alertId: string) =>
  `tb.override.${experimentId}.${alertId}`;

function read(key: string): Verdict | null {
  const value = window.localStorage.getItem(key);
  return value === "escalate" || value === "dismiss" ? value : null;
}

// Demo of the analyst's final call. The system is decision support: the analyst decides.
// The verdict stays in this browser (localStorage); the API is read-only.
export function AnalystOverride({
  experimentId,
  alertId,
}: {
  experimentId: string;
  alertId: string;
}) {
  const key = overrideKey(experimentId, alertId);
  const [verdict, setVerdict] = useState<Verdict | null>(() => read(key));
  const save = (next: Verdict | null) => {
    if (next === null) {
      window.localStorage.removeItem(key);
    } else {
      window.localStorage.setItem(key, next);
    }
    setVerdict(next);
  };
  return (
    <Stack spacing={1} sx={{ my: 2 }}>
      <Typography variant="subtitle1" component="h3">
        Analyst decision (demo)
      </Typography>
      <Stack direction="row" spacing={2} sx={{ alignItems: "center" }}>
        <ToggleButtonGroup
          exclusive
          size="small"
          value={verdict}
          aria-label="analyst decision"
          onChange={(_, next: Verdict | null) => {
            if (next !== null) save(next);
          }}
        >
          <ToggleButton value="escalate">Escalate</ToggleButton>
          <ToggleButton value="dismiss">Dismiss</ToggleButton>
        </ToggleButtonGroup>
        <Button
          size="small"
          disabled={verdict === null}
          onClick={() => {
            save(null);
          }}
        >
          Clear
        </Button>
      </Stack>
      <Alert severity="info" variant="outlined">
        Kept only in this browser; nothing is sent to the server.
      </Alert>
    </Stack>
  );
}
