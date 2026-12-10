import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { ApiError, api, figureUrl } from "./api/client";
import { overrideKey } from "./components/AnalystOverride";
import { EXP, HOSTILE, routes } from "./test/fixtures";
import { renderAt, stubApi } from "./test/render";

describe("Overview", () => {
  it("lists experiments with links to every view", async () => {
    stubApi(routes);
    renderAt(<App />);
    expect(await screen.findByText("e0b_dev_gate_pilot")).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "experiments" });
    expect(within(table).getByRole("link", { name: "Compare" })).toHaveAttribute(
      "href",
      `/compare?experiment=${EXP}`,
    );
    expect(screen.getByText(/no alert is ever closed automatically/)).toBeInTheDocument();
  });

  it("says when there are no results", async () => {
    stubApi({ "/api/experiments": [] });
    renderAt(<App />);
    expect(await screen.findByText("No experiment has results yet.")).toBeInTheDocument();
  });

  it("shows API errors", async () => {
    stubApi({});
    renderAt(<App />);
    expect(await screen.findByText(/HTTP 404/)).toBeInTheDocument();
  });

  it("has a not-found page", () => {
    stubApi(routes);
    renderAt(<App />, "/nope");
    expect(screen.getByText("Page not found.")).toBeInTheDocument();
  });
});

describe("Compare", () => {
  it("asks for an experiment first", () => {
    stubApi(routes);
    renderAt(<App />, "/compare");
    expect(screen.getByText("Choose an experiment.")).toBeInTheDocument();
  });

  it("shows tables and the comparison figures", async () => {
    stubApi(routes);
    renderAt(<App />, `/compare?experiment=${EXP}`);
    const summary = await screen.findByRole("table", { name: "summary" });
    expect(within(summary).getByText("0.50 [0.10, 0.90]")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "comparisons" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Trade-off" })).toHaveAttribute(
      "src",
      figureUrl(EXP, "tradeoff"),
    );
    expect(screen.queryByRole("img", { name: "Forest" })).not.toBeInTheDocument();
    expect(screen.getByText("Lower left is better.")).toBeInTheDocument();
  });
});

describe("Ablations", () => {
  it("shows the forest plot, latency table and figure", async () => {
    stubApi(routes);
    renderAt(<App />, `/ablations?experiment=${EXP}`);
    expect(await screen.findByRole("img", { name: "Forest" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "latency" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Latency" })).toBeInTheDocument();
  });

  it("explains a missing forest plot", async () => {
    const detail = routes[`/api/experiments/${EXP}`];
    stubApi({ ...routes, [`/api/experiments/${EXP}`]: { ...detail, figures: [] } });
    renderAt(<App />, `/ablations?experiment=${EXP}`);
    expect(await screen.findByText(/No forest plot/)).toBeInTheDocument();
  });
});

describe("Alerts", () => {
  it("filters to missed attacks and opens an alert", async () => {
    stubApi(routes);
    const user = userEvent.setup();
    renderAt(<App />, `/alerts?experiment=${EXP}`);
    const list = await screen.findByRole("list", { name: "alerts" });
    expect(within(list).getByText("b-1")).toBeInTheDocument();
    await user.click(screen.getByLabelText(/Only alerts with a missed attack/));
    expect(within(list).queryByText("b-1")).not.toBeInTheDocument();
    expect(screen.getByText("Choose an alert.")).toBeInTheDocument();
    await user.click(within(list).getByText("a-1"));
    expect(await screen.findByText("react (m)")).toBeInTheDocument();
    expect(screen.getByText("forced: gate")).toBeInTheDocument();
  });

  it("renders hostile ledger text as text", async () => {
    stubApi(routes);
    renderAt(<App />, `/alerts?experiment=${EXP}&alert=a-1`);
    expect(await screen.findByText(HOSTILE)).toBeInTheDocument();
    expect(document.querySelector("img[onerror]")).toBeNull();
  });

  it("keeps the analyst override in this browser only", async () => {
    stubApi(routes);
    const user = userEvent.setup();
    renderAt(<App />, `/alerts?experiment=${EXP}&alert=a-1`);
    await user.click(await screen.findByRole("button", { name: "Escalate" }));
    expect(window.localStorage.getItem(overrideKey(EXP, "a-1"))).toBe("escalate");
    await user.click(screen.getByRole("button", { name: "Clear" }));
    expect(window.localStorage.getItem(overrideKey(EXP, "a-1"))).toBeNull();
    const calls = vi
      .mocked(fetch)
      .mock.calls.map(([path]) => (typeof path === "string" ? path : ""));
    expect(calls.every((path) => path.startsWith("/api/"))).toBe(true);
  });

  it("restores a saved override", async () => {
    window.localStorage.setItem(overrideKey(EXP, "a-1"), "dismiss");
    stubApi(routes);
    renderAt(<App />, `/alerts?experiment=${EXP}&alert=a-1`);
    expect(await screen.findByRole("button", { name: "Dismiss" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("picking another experiment clears the alert", async () => {
    stubApi(routes);
    const user = userEvent.setup();
    renderAt(<App />, `/alerts?experiment=ffffffffffffffff&alert=a-1`);
    await user.click(await screen.findByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: /e0b_dev_gate_pilot/ }));
    expect(await screen.findByText("Choose an alert.")).toBeInTheDocument();
  });
});

describe("api client", () => {
  it("encodes identifiers and reports HTTP errors", async () => {
    stubApi({});
    await expect(api.alert(EXP, "a/../b")).rejects.toBeInstanceOf(ApiError);
    const [path] = vi.mocked(fetch).mock.calls[0] ?? [];
    expect(path).toBe(`/api/experiments/${EXP}/alerts/a%2F..%2Fb`);
  });
});
