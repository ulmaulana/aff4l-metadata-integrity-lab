import type { MemberOut } from "../../api/types";
import { formatBytes, formatDigest } from "../../lib/format";
import { DataTable, dataTableColumnHelper } from "../ui/DataTable";
import { MEMBER_ROLE_LABELS } from "./labels";

const column = dataTableColumnHelper<MemberOut>();
const columns = column.columns([
  column.accessor("name", { header: "Member", meta: { mono: true } }),
  column.accessor("role", { header: "Role", cell: (info) => MEMBER_ROLE_LABELS[info.getValue()] }),
  column.accessor("compressed", {
    header: "Stored as",
    cell: (info) => (info.getValue() ? "Deflate" : "Stored"),
  }),
  column.accessor("size", {
    header: "Size",
    cell: (info) => formatBytes(info.getValue()),
    meta: { align: "end" },
  }),
]);

/** The members of a container with role and size; each row opens its SHA-256. */
export function MemberTable({ members }: { members: MemberOut[] }) {
  return (
    <DataTable
      caption="Members"
      captionHidden
      columns={columns}
      data={members}
      getRowId={(member) => member.name}
      getRowLabel={(member) => member.name}
      renderExpandedRow={(member) => (
        <p className="flex flex-col gap-xs">
          <span className="type-label-sm text-secondary">SHA-256 of the member</span>
          <code className="type-code-sm break-words text-primary">
            {formatDigest(member.sha256)}
          </code>
        </p>
      )}
    />
  );
}
