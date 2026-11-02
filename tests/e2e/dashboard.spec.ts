import { test, expect } from "@playwright/test";
test.beforeEach(async ({ page }) => {
  await page.goto("/tests/demo.html");
});
test("audits a product, shows evidence, reviews and downloads export", async ({
  page,
}) => {
  await page.getByPlaceholder("123, 456, 789").fill("123");
  await page
    .getByRole("combobox", { name: "Tipo de análise" })
    .selectOption("catalog_quality");
  await page.getByRole("button", { name: "Iniciar análise" }).click();
  await expect(
    page.getByRole("heading", { name: "Volume divergente" }),
  ).toBeVisible();
  await expect(
    page.getByText("Embalagem de 300 ml", { exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: ".tools/dashboard-preview.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "Aprovar", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Aprovado");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar CSV" }).click();
  expect((await download).suggestedFilename()).toBe(
    "auditoria-job-hibrido.csv",
  );
});
test("changing account removes previous findings and chat state", async ({
  page,
}) => {
  await page.getByPlaceholder("123, 456, 789").fill("123");
  await page
    .getByRole("combobox", { name: "Tipo de análise" })
    .selectOption("catalog_quality");
  await page.getByRole("button", { name: "Iniciar análise" }).click();
  await expect(page.getByText("Volume divergente")).toBeVisible();
  await page.getByLabel("Conta do teste").selectOption("outra-conta");
  await expect(page.getByText("Volume divergente")).toHaveCount(0);
  await expect(page.getByText("Comece por um produto")).toBeVisible();
});
test("chat is keyboard accessible and has no approve or write controls", async ({
  page,
}) => {
  await page.getByRole("button", { name: "Assistente", exact: true }).click();
  await page.getByLabel("Mensagem", { exact: true }).fill("/auditar 123");
  await page.getByLabel("Mensagem", { exact: true }).press("Enter");
  await expect(page.getByRole("log")).toContainText("Solicitação recebida");
  await expect(
    page.getByRole("button", { name: "Aprovar", exact: true }),
  ).toHaveCount(0);
});

test("typed audit sections show observed zero stock and keep denied modules out of result cards", async ({
  page,
}) => {
  await page.getByPlaceholder("123, 456, 789").fill("123");
  await page
    .getByRole("combobox", { name: "Tipo de análise" })
    .selectOption("inventory_availability");
  await page.getByRole("button", { name: "Iniciar análise" }).click();
  await expect(
    page.getByRole("heading", { name: "Estoque e disponibilidade" }),
  ).toBeVisible();
  await expect(page.getByText(/Total 0/)).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Qualidade do cadastro" }),
  ).toHaveCount(0);
  await page
    .getByRole("combobox", { name: "Tipo de análise" })
    .selectOption("complete");
  await page.getByRole("button", { name: "Iniciar análise" }).click();
  await expect(
    page.getByRole("heading", { name: "Qualidade do cadastro" }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "Vendas" })).toHaveCount(0);
  await page.getByText(/Produto 123 · Não analisado/).click();
  await expect(page.getByText(/Vendas · Acesso negado/)).toBeVisible();
});
