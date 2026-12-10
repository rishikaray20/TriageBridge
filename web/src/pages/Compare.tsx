import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import type { ExperimentDetail } from "../api/client";
import { useExperiment } from "../api/hooks";
import { DataTable } from "../components/DataTable";
import { ExperimentPicker, useSelectedExperiment } from "../components/ExperimentPicker";
import { FigureView } from "../components/FigureView";
import { QueryState } from "../components/QueryState";

const COMPARE_FIGURES = new Set(["tradeoff", "models"]);

function CompareBody({ detail }: { detail: ExperimentDetail }) {
  const { summary, comparisons } = detail.tables;
  const figures = detail.figures.filter((f) => COMPARE_FIGURES.has(f.name));
  return (
    <Stack spacing={3}>
      {summary && <DataTable table={summary} />}
      {comparisons && <DataTable table={comparisons} />}
      {figures.map((figure) => (
        <FigureView key={figure.name} experimentId={detail.experiment.id} figure={figure} />
      ))}
    </Stack>
  );
}

export function Compare() {
  const [selected] = useSelectedExperiment();
  const detail = useExperiment(selected);
  return (
    <>
      <Typography variant="h5" component="h1" gutterBottom>
        Compare configurations
      </Typography>
      <ExperimentPicker />
      {selected === null ? (
        <Typography>Choose an experiment.</Typography>
      ) : (
        <QueryState query={detail}>{(data) => <CompareBody detail={data} />}</QueryState>
      )}
    </>
  );
}
