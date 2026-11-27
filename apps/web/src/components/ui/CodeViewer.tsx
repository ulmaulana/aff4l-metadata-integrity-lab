import { Fragment } from "react";
import { cn } from "../../lib/cn";

export interface CodeViewerProps {
  /** File name of the member, for example "information.turtle". */
  title: string;
  code: string;
  className?: string;
}

/** Splits text into lines; a final newline does not start an extra line. */
export function splitLines(text: string): string[] {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  if (lines.length > 1 && lines.at(-1) === "") lines.pop();
  return lines;
}

/** Martian Mono source on concrete with gray line numbers. */
export function CodeViewer({ title, code, className }: CodeViewerProps) {
  const lines = code === "" ? [] : splitLines(code);
  return (
    <figure className={cn("flex min-w-0 flex-col gap-sm", className)}>
      <figcaption className="type-code-sm text-secondary">{title}</figcaption>
      {lines.length === 0 ? (
        <p className="type-body-sm text-secondary">This member is empty.</p>
      ) : (
        <div
          role="region"
          aria-label={`${title} source`}
          tabIndex={0}
          className="max-w-full overflow-x-auto bg-neutral"
        >
          <pre className="type-code-md text-primary">
            <code className="grid grid-cols-[max-content_1fr] gap-x-md">
              {lines.map((line, index) => (
                <Fragment key={index}>
                  <span
                    aria-hidden="true"
                    className="text-right text-secondary tabular-nums select-none"
                  >
                    {index + 1}
                  </span>
                  <span className="whitespace-pre">{line === "" ? " " : line}</span>
                </Fragment>
              ))}
            </code>
          </pre>
        </div>
      )}
    </figure>
  );
}
