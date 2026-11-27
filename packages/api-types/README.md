# @coverage/api-types

TypeScript types for the AFF4-L Coverage Lab HTTP API, generated from the
OpenAPI schema that `apps/api` produces. `apps/web` talks to the API only
through these types.

`src/schema.d.ts` is a generated file. Never edit it by hand. When the API
schema changes, place the new `openapi.json` in this folder and regenerate:

```powershell
pnpm --filter @coverage/api-types generate
```

The script runs `openapi-typescript openapi.json -o src/schema.d.ts`
(openapi-typescript 7.13.0). That release declares a TypeScript 5 peer range;
the workspace allows TypeScript 6.0.3 for it in `pnpm-workspace.yaml`
(`peerDependencyRules`).

No schema has been generated yet: the API contract does not exist, so this
package holds no types until the first `openapi.json` is produced.
