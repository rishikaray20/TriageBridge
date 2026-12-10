import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import List from "@mui/material/List";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemText from "@mui/material/ListItemText";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import { useSearchParams } from "react-router";
import type { AlertSummary } from "../api/client";
import { useAlert, useAlerts } from "../api/hooks";
import { AnalystOverride } from "../components/AnalystOverride";
import { DecisionCard } from "../components/DecisionCard";
import { ExperimentPicker, useSelectedExperiment } from "../components/ExperimentPicker";
import { QueryState } from "../components/QueryState";

const missed = (alert: AlertSummary) => Object.values(alert.outcomes).includes("FN");

function AlertList({
  alerts,
  onSelect,
}: {
  alerts: AlertSummary[];
  onSelect: (id: string) => void;
}) {
  const [onlyMissed, setOnlyMissed] = useState(false);
  const shown = onlyMissed ? alerts.filter(missed) : alerts;
  return (
    <>
      <FormControlLabel
        control={
          <Switch
            checked={onlyMissed}
            onChange={(event) => {
              setOnlyMissed(event.target.checked);
            }}
          />
        }
        label="Only alerts with a missed attack (FN)"
      />
      <List dense aria-label="alerts">
        {shown.map((alert) => (
          <ListItemButton
            key={alert.alert_id}
            onClick={() => {
              onSelect(alert.alert_id);
            }}
          >
            <ListItemText
              primary={alert.alert_id}
              secondary={`${alert.scenario} · ${alert.attack ? "attack" : "benign"} · ${Object.values(alert.outcomes).join(" ")}`}
            />
          </ListItemButton>
        ))}
      </List>
    </>
  );
}

function AlertDetail({ experimentId, alertId }: { experimentId: string; alertId: string }) {
  const alert = useAlert(experimentId, alertId);
  return (
    <QueryState query={alert}>
      {(data) => (
        <Stack spacing={2}>
          <Typography variant="h6" component="h2">
            {data.alert_id} ({data.attack ? "attack" : "benign"}, {data.scenario})
          </Typography>
          <AnalystOverride experimentId={experimentId} alertId={data.alert_id} />
          {data.decisions.map((decision) => (
            <DecisionCard key={decision.config_id} decision={decision} />
          ))}
        </Stack>
      )}
    </QueryState>
  );
}

export function Alerts() {
  const [selected] = useSelectedExperiment();
  const [params, setParams] = useSearchParams();
  const alertId = params.get("alert");
  const alerts = useAlerts(selected);
  const choose = (id: string) => {
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.set("alert", id);
      return next;
    });
  };
  return (
    <>
      <Typography variant="h5" component="h1" gutterBottom>
        Alert investigation
      </Typography>
      <ExperimentPicker />
      {selected === null ? (
        <Typography>Choose an experiment.</Typography>
      ) : (
        <Grid container spacing={3}>
          <Grid size={{ xs: 12, md: 4 }}>
            <QueryState query={alerts}>
              {(items) => <AlertList alerts={items} onSelect={choose} />}
            </QueryState>
          </Grid>
          <Grid size={{ xs: 12, md: 8 }}>
            {alertId === null ? (
              <Typography>Choose an alert.</Typography>
            ) : (
              <AlertDetail experimentId={selected} alertId={alertId} />
            )}
          </Grid>
        </Grid>
      )}
    </>
  );
}
