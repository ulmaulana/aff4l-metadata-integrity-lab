import { Link } from "react-router";
import type { ContainerOut } from "../../api/types";
import { formatBytes, formatDigest } from "../../lib/format";

/** Confirms a container the api recorded, with a link to its inspector. */
export function AddedContainer({ container }: { container: ContainerOut }) {
  return (
    <p className="type-body-md text-primary">
      Added{" "}
      <Link to={`/containers/${String(container.id)}`} className="underline underline-offset-2">
        {container.display_name}
      </Link>{" "}
      ({formatBytes(container.size)}), digest{" "}
      <code className="type-code-sm break-words">{formatDigest(container.digest)}</code>
    </p>
  );
}
