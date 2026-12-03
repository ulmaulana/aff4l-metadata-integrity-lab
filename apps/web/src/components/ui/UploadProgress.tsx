import type { UploadProgress as Progress } from "../../api/uploads";
import { formatBytes, formatPercent } from "../../lib/format";

/**
 * How far an upload is: an ink bar on paper and the sizes in words ("1.0 KB",
 * "4.2 MB", so a small log reads right). Nothing animates on its own.
 */
export function UploadProgress({ progress }: { progress: Progress }) {
  return (
    <>
      <progress
        aria-label="Upload progress"
        value={progress.sent}
        max={progress.total}
        className={[
          "h-2 w-full max-w-96 appearance-none rounded-none bg-on-primary",
          "[&::-webkit-progress-bar]:bg-on-primary [&::-webkit-progress-value]:bg-primary",
          "[&::-moz-progress-bar]:bg-primary",
        ].join(" ")}
      />
      <p className="type-label-sm text-secondary tabular-nums">
        {formatBytes(progress.sent)} of {formatBytes(progress.total)} sent (
        {formatPercent(progress.sent, progress.total)})
      </p>
    </>
  );
}
