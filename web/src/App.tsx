import Alert from "@mui/material/Alert";
import AppBar from "@mui/material/AppBar";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Toolbar from "@mui/material/Toolbar";
import Typography from "@mui/material/Typography";
import { NavLink, Route, Routes } from "react-router";
import { Ablations } from "./pages/Ablations";
import { Alerts } from "./pages/Alerts";
import { Compare } from "./pages/Compare";
import { Overview } from "./pages/Overview";

const PAGES = [
  { path: "/", label: "Overview" },
  { path: "/compare", label: "Compare" },
  { path: "/alerts", label: "Alerts" },
  { path: "/ablations", label: "Ablations" },
] as const;

export function App() {
  return (
    <>
      <AppBar position="static" color="default" elevation={0}>
        <Toolbar component="nav" aria-label="main">
          <Typography variant="h6" component="span" sx={{ mr: 3 }}>
            TriageBench
          </Typography>
          {PAGES.map((page) => (
            <Button key={page.path} component={NavLink} to={page.path} end>
              {page.label}
            </Button>
          ))}
        </Toolbar>
      </AppBar>
      <Container component="main" sx={{ py: 3 }}>
        <Alert severity="warning" sx={{ mb: 3 }}>
          Decision support for analysts: no alert is ever closed automatically.
        </Alert>
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/ablations" element={<Ablations />} />
          <Route path="*" element={<Typography>Page not found.</Typography>} />
        </Routes>
      </Container>
    </>
  );
}
