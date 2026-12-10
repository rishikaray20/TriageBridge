// Typed, read-only access to the dashboard API. Types come from the API's OpenAPI document
// (`npm run api:types`), so a server change that breaks the client fails `tsc`.
import type { components } from "./schema";

type Schemas = components["schemas"];
export type Experiment = Schemas["Experiment"];
export type ExperimentDetail = Schemas["ExperimentDetail"];
export type ReportTable = Schemas["Table"];
export type Figure = Schemas["Figure"];
export type AlertSummary = Schemas["AlertSummary"];
export type Alert = Schemas["Alert"];
export type Decision = Schemas["Decision"];
export type Step = Schemas["Step"];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    path: string,
  ) {
    super(`${path} failed with HTTP ${status}`);
    this.name = "ApiError";
  }
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path, { headers: { Accept: "application/json" } });
  if (!response.ok) {
    throw new ApiError(response.status, path);
  }
  return (await response.json()) as T;
}

const experimentPath = (id: string): string => `/api/experiments/${encodeURIComponent(id)}`;

export const api = {
  experiments: () => getJson<Experiment[]>("/api/experiments"),
  experiment: (id: string) => getJson<ExperimentDetail>(experimentPath(id)),
  alerts: (id: string) => getJson<AlertSummary[]>(`${experimentPath(id)}/alerts`),
  alert: (id: string, alertId: string) =>
    getJson<Alert>(`${experimentPath(id)}/alerts/${encodeURIComponent(alertId)}`),
};

export function figureUrl(experimentId: string, name: string): string {
  return `${experimentPath(experimentId)}/figures/${encodeURIComponent(name)}.png`;
}
