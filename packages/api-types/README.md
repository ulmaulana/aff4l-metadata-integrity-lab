# @coverage/api-types

TypeScript types for the AFF4-L Coverage Lab HTTP API, generated from the
OpenAPI schema that `apps/api` writes to `apps/api/openapi.json`. `apps/web`
talks to the API only through these types.

`src/schema.d.ts` is a generated file. Never edit it by hand. When the API
schema changes, regenerate it and check it:

```powershell
pnpm --filter @coverage/api-types generate
pnpm --filter @coverage/api-types typecheck
```

`generate` runs `openapi-typescript ../../apps/api/openapi.json -o
src/schema.d.ts` (openapi-typescript 7.13.0). That release declares a
TypeScript 5 peer range; the workspace allows TypeScript 6.0.3 for it in
`pnpm-workspace.yaml` (`peerDependencyRules`). `typecheck` compiles the
generated file with `strict` and without `skipLibCheck`.

Use the schemas through `components["schemas"]`, for example
`components["schemas"]["ContainerOut"]`; `apps/web/src/api/types.ts` gives the
ones the web app uses short names.
