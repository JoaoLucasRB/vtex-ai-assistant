import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { adminUrl } from "./config";

it("uses the builder-required Admin prefix consistently in navigation and extension links", () => {
  const routes = JSON.parse(readFileSync(new URL("../../vtex-admin/admin/routes.json", import.meta.url), "utf8"));
  const navigation = JSON.parse(readFileSync(new URL("../../vtex-admin/admin/navigation.json", import.meta.url), "utf8"));
  const path = new URL(adminUrl("hibrido")).pathname;
  expect(path).toBe("/admin/app/catalog-ai");
  expect(routes["admin.app.catalog-ai"].path).toBe(path);
  expect(navigation.subSectionItems[0].path).toBe(path);
});
