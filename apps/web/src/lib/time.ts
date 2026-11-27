/** Formats an ISO 8601 instant as `YYYY-MM-DD HH:MM:SS UTC` (24 hour, DESIGN.md). */
export function formatTimestamp(iso: string): string {
  const time = Date.parse(iso);
  if (Number.isNaN(time)) throw new RangeError(`Not an ISO 8601 timestamp: ${iso}`);
  return `${new Date(time).toISOString().slice(0, 19).replace("T", " ")} UTC`;
}
