import { useId, useRef, useState, type SubmitEvent } from "react";
import {
  shareUrl,
  useCreateShareLink,
  useRevokeShareLink,
  useShareLinks,
  type ShareLinkCreated,
  type ShareLinkOut,
} from "../../api/run-sets";
import { formatTimestamp } from "../../lib/time";
import { Button } from "../ui/Button";
import { ErrorState, LoadingState } from "../ui/states";
import { Checkbox } from "./Checkbox";
import { describeApiError } from "../../api/client";

/** Copies text with the Clipboard API; false when the browser refuses. */
async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function CreatedLink({ created }: { created: ShareLinkCreated }) {
  const fieldId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [copy, setCopy] = useState<"idle" | "copied" | "refused">("idle");
  const url = shareUrl(created.token);

  return (
    <div className="flex flex-col gap-sm border-l-2 border-l-primary bg-on-primary px-md py-md">
      <p className="type-label-md text-primary">
        Share link {created.id} created{created.allow_rerun ? ", re-run allowed" : ", read-only"}.
      </p>
      <p className="type-body-sm text-secondary">
        Copy it now: the link is shown only once. Anyone with it can read this run set until you
        revoke it.
      </p>
      <label htmlFor={fieldId} className="type-label-md text-secondary">
        Share link
      </label>
      <div className="flex flex-wrap items-start gap-sm">
        <input
          ref={inputRef}
          id={fieldId}
          readOnly
          value={url}
          onFocus={(event) => {
            event.currentTarget.select();
          }}
          className="h-10 min-w-0 flex-1 basis-64 rounded-none border border-graphite bg-on-primary px-3 type-code-md text-primary"
        />
        <Button
          onClick={() => {
            void copyText(url).then((copied) => {
              setCopy(copied ? "copied" : "refused");
              if (!copied) inputRef.current?.select();
            });
          }}
        >
          Copy link
        </Button>
      </div>
      <p role="status" className="type-body-sm text-secondary">
        {copy === "copied" ? "Link copied." : null}
        {copy === "refused"
          ? "The browser did not allow copying. The link is selected; copy it with the keyboard."
          : null}
      </p>
    </div>
  );
}

function LinkRow({ link, runSetId }: { link: ShareLinkOut; runSetId: number }) {
  const revoke = useRevokeShareLink(runSetId);
  return (
    <li className="flex flex-wrap items-center justify-between gap-md border-t border-b border-t-hairline-light border-b-hairline-dark py-sm">
      <div className="flex min-w-0 flex-col gap-xs">
        <span className="type-label-md text-primary">
          Link {link.id} · {link.allow_rerun ? "Re-run allowed" : "Read-only"} ·{" "}
          {link.active ? "Active" : "Revoked"}
        </span>
        <span className="type-code-sm text-secondary">
          Created {formatTimestamp(link.created_at)}
          {link.revoked_at === null ? "" : `, revoked ${formatTimestamp(link.revoked_at)}`}
        </span>
        {revoke.isError ? (
          <span role="alert" className="type-body-sm text-primary">
            Revoking the link failed. {describeApiError(revoke.error)}
          </span>
        ) : null}
      </div>
      {link.active ? (
        <Button
          aria-label={`Revoke link ${String(link.id)}`}
          disabled={revoke.isPending}
          onClick={() => {
            revoke.mutate(link.id);
          }}
        >
          Revoke link
        </Button>
      ) : null}
    </li>
  );
}

/**
 * Share links (PRD F8): read-only links to this run set, with or without
 * re-run for signed-in examiners. The token is in the fragment of
 * `/share#<token>` and is shown once, right after the link is created.
 */
export function ShareLinksPanel({ runSetId }: { runSetId: number }) {
  const links = useShareLinks(runSetId);
  const create = useCreateShareLink(runSetId);
  const [allowRerun, setAllowRerun] = useState(false);

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    create.mutate(allowRerun);
  };

  return (
    <div className="flex flex-col gap-md">
      <form onSubmit={onSubmit} className="flex flex-col items-start gap-sm">
        <Checkbox
          label="Allow re-run"
          description="A signed-in examiner may re-run one run at a time. Re-runs count against the examiner's quota."
          checked={allowRerun}
          onChange={(event) => {
            setAllowRerun(event.currentTarget.checked);
          }}
        />
        <Button type="submit" disabled={create.isPending}>
          Create share link
        </Button>
      </form>
      {create.isError ? (
        <p role="alert" className="type-body-md text-primary">
          Creating the share link failed. {describeApiError(create.error)}
        </p>
      ) : null}
      {create.data === undefined ? null : <CreatedLink created={create.data} />}

      {links.isPending ? <LoadingState label="Loading the share links." /> : null}
      {links.isError ? (
        <ErrorState
          step="Loading the share links"
          detail={describeApiError(links.error)}
          retryLabel="Reload share links"
          onRetry={() => {
            void links.refetch();
          }}
        />
      ) : null}
      {links.data === undefined ? null : links.data.links.length === 0 ? (
        <p className="type-body-md text-secondary">
          No share links yet. Create one to let an examiner read this run set.
        </p>
      ) : (
        <ul aria-label="Share links" className="flex flex-col">
          {links.data.links.map((link) => (
            <LinkRow key={link.id} link={link} runSetId={runSetId} />
          ))}
        </ul>
      )}
    </div>
  );
}
