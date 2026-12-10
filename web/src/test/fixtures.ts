import type { Alert, AlertSummary, Experiment, ExperimentDetail } from "../api/client";

export const EXP = "0123456789abcdef";
export const HOSTILE = "<img src=x onerror=alert(1)>";

export const experiment: Experiment = {
  id: EXP,
  name: "e0b_dev_gate_pilot",
  decisions: 2,
  label_method: "m-v1",
  resamples: 200,
  seed: 7,
  reference: "es",
};

const table = (name: string, columns: string[], rows: string[][]) => ({
  name,
  caption: `${name} caption`,
  columns,
  rows,
  numeric: columns.map((_, i) => i > 0),
});

export const detail: ExperimentDetail = {
  experiment,
  tables: {
    summary: table("summary", ["Configuration", "FNR"], [["react", "0.50 [0.10, 0.90]"]]),
    comparisons: table("comparisons", ["A", "p"], [["es", "0.5000"]]),
    latency: table("latency", ["Configuration", "Median s"], [["react", "120"]]),
  },
  figures: [
    { name: "tradeoff", kind: "scatter", title: "Trade-off", note: "Lower left is better." },
    { name: "ablation_forest", kind: "forest", title: "Forest", note: "" },
    { name: "latency", kind: "distribution", title: "Latency", note: "" },
  ],
};

export const alerts: AlertSummary[] = [
  { alert_id: "a-1", scenario: "lab", attack: true, outcomes: { "react (m)": "FN" } },
  { alert_id: "b-1", scenario: "lab", attack: false, outcomes: { "react (m)": "TN" } },
];

export const alert: Alert = {
  alert_id: "a-1",
  scenario: "lab",
  attack: true,
  decisions: [
    {
      config_id: "cfg-r",
      config: "react",
      model: "m",
      decision: "dismiss",
      forced: false,
      forced_cause: null,
      seconds: 12.5,
      tool_calls: 1,
      outcome: "FN",
      steps: [
        {
          step: 1,
          kind: "tool_call",
          tool: "search_events",
          status: "hit",
          summary: HOSTILE,
          decision: "",
        },
      ],
    },
    {
      config_id: "cfg-e",
      config: "es",
      model: "m",
      decision: "escalate",
      forced: true,
      forced_cause: "gate",
      seconds: 30,
      tool_calls: 2,
      outcome: "TP",
      steps: [],
    },
  ],
};

export const routes = {
  "/api/experiments": [experiment],
  [`/api/experiments/${EXP}`]: detail,
  [`/api/experiments/${EXP}/alerts`]: alerts,
  [`/api/experiments/${EXP}/alerts/a-1`]: alert,
};
