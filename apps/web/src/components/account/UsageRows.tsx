import type { UsageOut } from "../../api/account";
import { CONTAINER_UPLOAD_LIMIT, EVIDENCE_UPLOAD_LIMIT } from "../../api/uploads";
import { MIB, formatPercent, formatSize, padCount } from "../../lib/format";
import { DisplayNumeral, DisplayRow } from "../ui/DisplayRow";
import { EngravedDivider } from "../ui/EngravedDivider";

/** Megabytes with one decimal, the number part of formatSize ("12.3"). */
function megabytes(bytes: number): string {
  return (Math.round((bytes / MIB) * 10) / 10).toFixed(1);
}

/**
 * Usage against quota (PRD section 9) as display rows: storage, the storage
 * that pending uploads reserve, runs started today (UTC) and jobs in the queue
 * at once. The limits come from the API. A started upload reserves its full
 * limit until its signed link expires, and the quota counts stored and
 * reserved bytes together.
 */
export function UsageRows({ usage }: { usage: UsageOut }) {
  const counted = usage.storage_bytes + usage.storage_reserved_bytes;
  return (
    <div className="flex flex-col">
      <DisplayRow
        label={`Limit ${formatSize(usage.storage_bytes_limit)} · ${formatPercent(usage.storage_bytes, usage.storage_bytes_limit)} used`}
        name="Storage"
        value={<DisplayNumeral>{megabytes(usage.storage_bytes)}</DisplayNumeral>}
        unit="MB"
      />
      <EngravedDivider />
      <DisplayRow
        label={`${formatSize(CONTAINER_UPLOAD_LIMIT)} per container upload, ${formatSize(EVIDENCE_UPLOAD_LIMIT)} per screenshot or log, until the upload link expires · ${formatPercent(counted, usage.storage_bytes_limit)} of the limit used or reserved`}
        name="Reserved by pending uploads"
        value={<DisplayNumeral>{megabytes(usage.storage_reserved_bytes)}</DisplayNumeral>}
        unit="MB"
      />
      <EngravedDivider />
      <DisplayRow
        label={`Limit ${String(usage.runs_per_day_limit)} per day (UTC) · ${formatPercent(usage.runs_today, usage.runs_per_day_limit)} used`}
        name="Runs today"
        value={<DisplayNumeral>{padCount(usage.runs_today)}</DisplayNumeral>}
        unit="runs"
      />
      <EngravedDivider />
      <DisplayRow
        label={`Limit ${String(usage.queued_jobs_limit)} at once · ${String(usage.pending_runs)} more waiting for a slot`}
        name="Queued jobs"
        value={<DisplayNumeral>{padCount(usage.queued_jobs)}</DisplayNumeral>}
        unit="jobs"
      />
    </div>
  );
}
