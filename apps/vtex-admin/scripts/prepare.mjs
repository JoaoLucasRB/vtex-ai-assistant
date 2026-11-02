import { cp, mkdir, readFile, writeFile, readdir } from "node:fs/promises";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";
const reactDirectory = fileURLToPath(new URL("../react/", import.meta.url));
process.chdir(reactDirectory);
const requireFromReact = createRequire(path.join(reactDirectory, "package.json"));
await mkdir("vendor", { recursive: true });
const filter = (source) =>
  !source.includes(".test.") && !source.includes("node_modules");
await cp("../../../packages/ui/src", "vendor/ui", { recursive: true, filter });
await cp("../../../packages/graphql-client/src", "vendor/graphql-client", {
  recursive: true,
  filter,
});
async function rewrite(dir) {
  for (const item of await readdir(dir, { withFileTypes: true })) {
    const file = dir + "/" + item.name;
    if (item.isDirectory()) await rewrite(file);
    else if (/\.tsx?$/.test(file)) {
      const source = await readFile(file, "utf8");
      let relative =
        "../".repeat(file.split("/").length - 2) + "graphql-client";
      await writeFile(
        file,
        source.replace(/(['"])@catalog\/graphql-client\1/g, '"' + relative + '"'),
      );
    }
  }
}
await rewrite("vendor/ui");
execFileSync(
  process.execPath,
  [
    requireFromReact.resolve("tailwindcss/lib/cli.js"),
    "-i",
    "../../../packages/ui/src/styles.css",
    "-o",
    "styles.generated.css",
    "--content",
    "./CatalogAI.tsx,./vendor/**/*.{ts,tsx}",
    "--config",
    "../tailwind.config.cjs",
  ],
  { stdio: "inherit" },
);
