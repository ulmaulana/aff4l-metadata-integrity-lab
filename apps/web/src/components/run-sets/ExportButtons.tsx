import { useState } from "react";
import { type ExportTarget } from "../../api/run-sets";
import { Button } from "../ui/Button";
import { describeApiError, downloadFromApi } from "../../api/client";

type ExportState =
  | { phase: "idle" }
  | { phase: "working"; format: "CSV" | "JSON" }
  | { phase: "done"; fileName: string }
  | { phase: "failed"; format: "CSV" | "JSON"; message: string };

/**
 * "Export CSV" and "Export JSON" (PRD F10): one row per finished run, or the
 * run set with all manifests. The file is fetched with the session and saved
 * under the server's name, so a failure is reported here, on the page.
 */
export function ExportButtons({ target }: { target: ExportTarget }) {
  const [state, setState] = useState<ExportState>({ phase: "idle" });

  const run = async (format: "CSV" | "JSON") => {
    setState({ phase: "working", format });
    try {
      const fileName =
        format === "CSV"
          ? await downloadFromApi(target.csvPath, `${target.stem}.csv`, target.headers)
          : await downloadFromApi(target.jsonPath, `${target.stem}.json`, target.headers);
      setState({ phase: "done", fileName });
    } catch (error) {
      setState({ phase: "failed", format, message: describeApiError(error) });
    }
  };

  const working = state.phase === "working";
  return (
    <div className="flex flex-col items-start gap-sm">
      <div className="flex flex-wrap gap-sm">
        <Button
          disabled={working}
          onClick={() => {
            void run("CSV");
          }}
        >
          Export CSV
        </Button>
        <Button
          disabled={working}
          onClick={() => {
            void run("JSON");
          }}
        >
          Export JSON
        </Button>
      </div>
      <div role="status" className="type-body-sm text-secondary">
        {state.phase === "working" ? `Preparing the ${state.format} export.` : null}
        {state.phase === "done" ? (
          <>
            Saved <code className="type-code-sm text-primary">{state.fileName}</code>.
          </>
        ) : null}
      </div>
      {state.phase === "failed" ? (
        <p role="alert" className="type-body-md text-primary">
          Exporting {state.format} failed. {state.message}
        </p>
      ) : null}
    </div>
  );
}
