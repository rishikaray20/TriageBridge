import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";
import { Link as RouterLink } from "react-router";
import type { Experiment } from "../api/client";
import { useExperiments } from "../api/hooks";
import { QueryState } from "../components/QueryState";

function ExperimentRow({ experiment }: { experiment: Experiment }) {
  const query = `?experiment=${encodeURIComponent(experiment.id)}`;
  return (
    <TableRow>
      <TableCell>{experiment.name}</TableCell>
      <TableCell>
        <code>{experiment.id}</code>
      </TableCell>
      <TableCell align="right">{experiment.decisions}</TableCell>
      <TableCell>{experiment.label_method}</TableCell>
      <TableCell>
        <Stack direction="row" spacing={2}>
          <Link component={RouterLink} to={`/compare${query}`}>
            Compare
          </Link>
          <Link component={RouterLink} to={`/alerts${query}`}>
            Alerts
          </Link>
          <Link component={RouterLink} to={`/ablations${query}`}>
            Ablations
          </Link>
        </Stack>
      </TableCell>
    </TableRow>
  );
}

export function Overview() {
  const experiments = useExperiments();
  return (
    <>
      <Typography variant="h5" component="h1" gutterBottom>
        Experiments
      </Typography>
      <Typography variant="body2" color="text.secondary" gutterBottom>
        Results regenerated from the results store by <code>tb report build</code>. Read-only.
      </Typography>
      <QueryState query={experiments}>
        {(items) =>
          items.length === 0 ? (
            <Typography>No experiment has results yet.</Typography>
          ) : (
            <Table size="small" aria-label="experiments">
              <TableHead>
                <TableRow>
                  <TableCell>Name</TableCell>
                  <TableCell>Id</TableCell>
                  <TableCell align="right">Decisions</TableCell>
                  <TableCell>Label method</TableCell>
                  <TableCell>Views</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {items.map((experiment) => (
                  <ExperimentRow key={experiment.id} experiment={experiment} />
                ))}
              </TableBody>
            </Table>
          )
        }
      </QueryState>
    </>
  );
}
