# web

The AFF4-L Coverage Lab single-page app. Development commands are in the
repository's `README.md`.

## One origin

The web and the api share one origin (ADR 0005): the api serves `/api/*`.
`apiFetch` refuses any request that is not a same-origin path under `/api/`.
In development the Vite server proxies `/api` to `127.0.0.1:8000`.

## Security headers

`security-headers.mjs` is the single source of the web's response headers:
Content-Security-Policy, HSTS, `X-Content-Type-Options: nosniff`,
`Referrer-Policy: same-origin` and `Permissions-Policy`. `vite preview`, and
with it the Playwright suite, sends exactly these; the Vercel configuration
takes them from the same module:

```js
import { normalizeStorageOrigin, securityHeaders } from "./security-headers.mjs";
const headers = securityHeaders(normalizeStorageOrigin(process.env.VITE_COVERAGE_STORAGE_ORIGIN));
```

## Uploads

Containers (at most 25 MB) are not sent through the api function. The page
asks `POST /api/containers/uploads` for a signed upload URL, sends the file
there with visible progress, then calls
`POST /api/containers/uploads/{upload_id}/complete`, which records the
container or names why it was rejected.

The signed URL points to the Supabase project in production. Set its origin
at build time, for example `https://abcdefgh.supabase.co`:

```powershell
$env:VITE_COVERAGE_STORAGE_ORIGIN = "https://abcdefgh.supabase.co"
pnpm --filter web build
```

It is the only origin besides the web's own that the Content-Security-Policy
lets the page connect to, and the only one the upload client accepts. Leave it
unset for the local storage backend (development, tests, the Windows
presentation), where upload URLs stay on the web's origin under `/api/`.

## Share links

Share links carry their token in the URL fragment: `/share#<token>`.
Browsers never send the fragment to a server, so the token reaches no server
log; the api receives it as the `token` query parameter.
