import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import { figureUrl, type Figure } from "../api/client";

// The PNG drawn by `tb report build`; the same numbers are in the tables beside it.
export function FigureView({ experimentId, figure }: { experimentId: string; figure: Figure }) {
  return (
    <Box component="figure" sx={{ m: 0 }}>
      <Box
        component="img"
        src={figureUrl(experimentId, figure.name)}
        alt={figure.title}
        sx={{ maxWidth: "100%", height: "auto" }}
      />
      {figure.note !== "" && (
        <Typography component="figcaption" variant="caption" color="text.secondary">
          {figure.note}
        </Typography>
      )}
    </Box>
  );
}
