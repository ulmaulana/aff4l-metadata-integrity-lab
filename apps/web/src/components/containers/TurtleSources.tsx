import { useState } from "react";
import type { TurtleSourceOut } from "../../api/types";
import { CodeViewer } from "../ui/CodeViewer";
import { SegmentedControl } from "../ui/SegmentedControl";
import { EmptyState } from "../ui/states";

/** The Turtle members of a container in the code viewer, one at a time. */
export function TurtleSources({ sources }: { sources: TurtleSourceOut[] }) {
  const [selected, setSelected] = useState<string | null>(null);
  const first = sources[0];
  if (first === undefined) {
    return (
      <EmptyState
        title="No Turtle members."
        description="This container has no information.turtle or other Turtle store to show."
      />
    );
  }
  const current = sources.find((source) => source.member === selected) ?? first;
  return (
    <div className="flex flex-col gap-md">
      {sources.length > 1 ? (
        <SegmentedControl
          label="Turtle member"
          options={sources.map((source) => ({ value: source.member, label: source.member }))}
          value={current.member}
          onValueChange={setSelected}
          className="flex-wrap"
        />
      ) : null}
      <CodeViewer title={current.member} code={current.text} />
    </div>
  );
}
