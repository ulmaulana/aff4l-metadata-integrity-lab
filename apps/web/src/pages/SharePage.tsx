import { useLocation } from "react-router";
import { Page } from "../components/page/Page";
import { EmptyState } from "../components/ui/states";

/** Alphabet and length of share tokens (secrets.token_urlsafe; the API accepts 20 to 128). */
const SHARE_TOKEN = /^[A-Za-z0-9_-]{20,128}$/;

/**
 * Reads the share token from the URL fragment (`/share#<token>`). Browsers never
 * send the fragment to a server, so the token reaches no web server log; the
 * API receives it as the `token` query parameter, which it does not log.
 */
export function readShareToken(hash: string): string | null {
  const raw = hash.startsWith("#") ? hash.slice(1) : hash;
  let token: string;
  try {
    token = decodeURIComponent(raw);
  } catch {
    return null;
  }
  return SHARE_TOKEN.test(token) ? token : null;
}

/**
 * A run set opened through a share link, read-only (PRD F8). The token is a
 * credential and is never shown on the page.
 */
export function SharePage() {
  const token = readShareToken(useLocation().hash);
  return (
    <Page
      eyebrow="Read-only"
      title="Shared run set"
      description="A run set shared by link. You can read every result and re-run one run."
    >
      {token === null ? (
        <EmptyState
          title="This share link is incomplete."
          description="Open the full link you were given. The part after the # sign identifies the run set."
        />
      ) : (
        <EmptyState
          title="No shared results to show."
          description="The coverage matrix of the shared run set appears here."
        />
      )}
    </Page>
  );
}
