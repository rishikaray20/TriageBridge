import FormControl from "@mui/material/FormControl";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import { useSearchParams } from "react-router";
import { useExperiments } from "../api/hooks";

// The selected experiment lives in the URL (?experiment=<id>) so views can be linked.
export function useSelectedExperiment(): [string | null, (id: string) => void] {
  const [params, setParams] = useSearchParams();
  const select = (id: string) => {
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.set("experiment", id);
      next.delete("alert");
      return next;
    });
  };
  return [params.get("experiment"), select];
}

export function ExperimentPicker() {
  const experiments = useExperiments();
  const [selected, select] = useSelectedExperiment();
  const options = experiments.data ?? [];
  const value = options.some((e) => e.id === selected) ? (selected ?? "") : "";
  return (
    <FormControl size="small" sx={{ minWidth: 280, mb: 2 }}>
      <InputLabel id="experiment-label">Experiment</InputLabel>
      <Select
        labelId="experiment-label"
        label="Experiment"
        value={value}
        onChange={(event) => {
          select(event.target.value);
        }}
      >
        {options.map((experiment) => (
          <MenuItem key={experiment.id} value={experiment.id}>
            {experiment.name} ({experiment.decisions} decisions)
          </MenuItem>
        ))}
      </Select>
    </FormControl>
  );
}
