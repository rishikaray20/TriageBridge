import { expect, test } from "@playwright/test";

// Built app + `tb dashboard serve` over the committed results: no Ollama, OpenSearch or data.
test("overview, compare and an alert render from the committed results", async ({ page }) => {
  const response = await page.goto("/");
  expect(response?.headers()["content-security-policy"]).toContain("script-src 'self'");
  await expect(page.getByRole("heading", { name: "Experiments" })).toBeVisible();
  const table = page.getByRole("table", { name: "experiments" });
  await expect(table.getByText("e4_classical")).toBeVisible();

  await table
    .getByRole("row", { name: /e4_classical/ })
    .getByRole("link", { name: "Compare" })
    .click();
  await expect(page.getByRole("table", { name: "summary" })).toBeVisible();
  const figure = page.getByRole("img", { name: /workload against missed attacks/ });
  await expect(figure).toBeVisible();
  expect(await figure.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);

  await page.goto("/");
  await table
    .getByRole("row", { name: /e4_classical/ })
    .getByRole("link", { name: "Alerts" })
    .click();
  await page.getByRole("list", { name: "alerts" }).getByRole("button").first().click();
  await expect(page.getByText("Analyst decision (demo)")).toBeVisible();
});
