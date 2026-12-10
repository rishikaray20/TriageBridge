import Alert from "@mui/material/Alert";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import type { ExperimentDetail } from "../api/client";
import { useExperiment } from "../api/hooks";
import { DataTable } from "../components/DataTable";
import { ExperimentPicker, useSelectedExperiment } from "../components/ExperimentPicker";
import { FigureView } from "../components/FigureView";
import { QueryState } from "../components/QueryState";

function AblationBody({ detail }: { detail: ExperimentDetail }) {
  const forest = detail.figures.find((f) => f.name === "ablation_forest");
  const latency = detail.figures.find((f) => f.name === "latency");
  const id = detail.experiment.id;
  return (
    <Stack spacing={3}>
      {forest ? (
        <FigureView experimentId={id} figure={forest} />
      ) : (
        <Alert severity="info">
          No forest plot: it needs one model and at least two configurations.
        </Alert>
      )}
      {detail.tables.latency && <DataTable table={detail.tables.latency} />}
      {latency && <FigureView experimentId={id} figure={latency} />}
    </Stack>
  );
}

export function Ablations() {
  const [selected] = useSelectedExperiment();
  const detail = useExperiment(selected);
  return (
    <>
      <Typography variant="h5" component="h1" gutterBottom>
        Ablations and latency
      </Typography>
      <ExperimentPicker />
      {selected === null ? (
        <Typography>Choose an experiment.</Typography>
      ) : (
        <QueryState query={detail}>{(data) => <AblationBody detail={data} />}</QueryState>
      )}
    </>
  );
}
