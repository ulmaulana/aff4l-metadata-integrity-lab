FROM node:24-bookworm-slim

RUN corepack enable && corepack prepare pnpm@10.19.0 --activate

WORKDIR /app

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .prettierrc.json .prettierignore vercel.json ./
COPY apps/web/package.json apps/web/package.json
COPY packages/api-types/package.json packages/api-types/package.json
COPY infra/npm-denylist.txt infra/npm-denylist.txt
COPY infra/scripts/check-npm-denylist.mjs infra/scripts/check-npm-denylist.mjs
COPY infra/vercel/vercel-config.mjs infra/vercel/vercel-config.mjs

RUN pnpm install --frozen-lockfile --ignore-scripts \
    && pnpm deps:check

COPY docs/DESIGN.md docs/DESIGN.md
COPY packages/api-types packages/api-types
COPY apps/web apps/web

EXPOSE 4173
CMD ["pnpm", "--filter", "web", "dev", "--host", "0.0.0.0", "--port", "4173", "--strictPort"]
