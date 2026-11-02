import type { CodegenConfig } from "@graphql-codegen/cli";
const config: CodegenConfig = {
  schema: "contracts/graphql/schema.graphql",
 documents: "contracts/graphql/operations.graphql",
  generates: {
    "packages/graphql-client/src/generated/schema.ts": {
      plugins: ["typescript", "typescript-operations"],
      config: { scalars: { JSON: "unknown" } },
    },
  },
};
export default config;
