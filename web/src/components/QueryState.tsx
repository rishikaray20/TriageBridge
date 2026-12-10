import Alert from "@mui/material/Alert";
import CircularProgress from "@mui/material/CircularProgress";
import type { ReactNode } from "react";

interface Props<T> {
  query: { data: T | undefined; isPending: boolean; error: Error | null };
  children: (data: T) => ReactNode;
}

// Loading, error and data states for one query.
export function QueryState<T>({ query, children }: Props<T>) {
  if (query.error !== null) {
    return <Alert severity="error">Could not load data: {query.error.message}</Alert>;
  }
  if (query.isPending || query.data === undefined) {
    return <CircularProgress aria-label="loading" />;
  }
  return <>{children(query.data)}</>;
}
