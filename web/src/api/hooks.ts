import { useQuery } from "@tanstack/react-query";
import { api } from "./client";

export const useExperiments = () =>
  useQuery({ queryKey: ["experiments"], queryFn: api.experiments });

export const useExperiment = (id: string | null) =>
  useQuery({
    queryKey: ["experiment", id],
    queryFn: () => api.experiment(id ?? ""),
    enabled: id !== null,
  });

export const useAlerts = (id: string | null) =>
  useQuery({
    queryKey: ["alerts", id],
    queryFn: () => api.alerts(id ?? ""),
    enabled: id !== null,
  });

export const useAlert = (id: string | null, alertId: string | null) =>
  useQuery({
    queryKey: ["alert", id, alertId],
    queryFn: () => api.alert(id ?? "", alertId ?? ""),
    enabled: id !== null && alertId !== null,
  });
