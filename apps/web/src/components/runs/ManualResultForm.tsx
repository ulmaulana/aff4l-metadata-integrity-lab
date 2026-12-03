import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import * as api from "../../api/endpoints";
import type { RunDetailOut, Verdict } from "../../api/types";
import {
  EVIDENCE_UPLOAD_LIMIT,
  UploadFailure,
  uploadEvidence,
  type EvidenceContentType,
} from "../../api/uploads";
import { formatSize } from "../../lib/format";
import { errorDetail } from "../page/SignInPrompt";
import { Button } from "../ui/Button";
import { InputField } from "../ui/InputField";
import { SelectField } from "../ui/SelectField";

function inferEvidenceType(file: File): EvidenceContentType | null {
  if (file.type === "image/png" || file.name.toLowerCase().endsWith(".png")) return "image/png";
  if (
    file.type === "image/jpeg" ||
    file.name.toLowerCase().endsWith(".jpg") ||
    file.name.toLowerCase().endsWith(".jpeg")
  ) {
    return "image/jpeg";
  }
  if (file.type === "text/plain" || file.name.toLowerCase().endsWith(".txt")) return "text/plain";
  return null;
}

export interface ManualResultFormProps {
  runId: number;
  verifierLabel: string;
  onRecorded: (detail: RunDetailOut) => void;
}

/** Form for recording an examiner's manual verifier observation (PRD F6). */
export function ManualResultForm({ runId, verifierLabel, onRecorded }: ManualResultFormProps) {
  const [verdict, setVerdict] = useState<Verdict>("valid");
  const [toolVersion, setToolVersion] = useState("");
  const [note, setNote] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);

  const submit = useMutation({
    mutationFn: async () => {
      let evidenceUploadId: number | null = null;
      if (file !== null) {
        const contentType = inferEvidenceType(file);
        if (contentType === null) {
          throw new UploadFailure(
            "prepare",
            "Attach a PNG or JPEG screenshot or a plain text log (.txt).",
          );
        }
        evidenceUploadId = await uploadEvidence(runId, file, contentType);
      }
      return api.recordManualResult(runId, {
        verdict,
        tool_version: toolVersion.trim(),
        note,
        evidence_upload_id: evidenceUploadId,
      });
    },
    onSuccess: (detail) => {
      setValidationError(null);
      onRecorded(detail);
    },
  });

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (toolVersion.trim() === "") {
      setValidationError("Enter the verifier version shown in its About dialog.");
      return;
    }
    if (file !== null && file.size > EVIDENCE_UPLOAD_LIMIT) {
      setValidationError(
        `The file is ${formatSize(file.size, "up")}; the limit is ${formatSize(EVIDENCE_UPLOAD_LIMIT)}.`,
      );
      return;
    }
    setValidationError(null);
    submit.mutate();
  };

  return (
    <form noValidate onSubmit={onSubmit} className="flex flex-col items-start gap-md pt-sm">
      <p className="type-label-md text-primary">
        Record manual result for {verifierLabel} (marked as manually recorded)
      </p>
      <div className="grid w-full max-w-192 grid-cols-1 gap-md md:grid-cols-2">
        <SelectField
          label="Observed verdict"
          value={verdict}
          disabled={submit.isPending}
          onChange={(event) => {
            const value = event.currentTarget.value;
            if (value === "valid" || value === "invalid" || value === "error") setVerdict(value);
          }}
        >
          <option value="valid">Valid</option>
          <option value="invalid">Invalid</option>
          <option value="error">Error</option>
        </SelectField>
        <InputField
          label="Verifier version"
          placeholder="e.g. Factum 2.6.0 or v2.11.0"
          value={toolVersion}
          disabled={submit.isPending}
          onChange={(event) => {
            setToolVersion(event.currentTarget.value);
          }}
        />
        <InputField
          label="Observed output or note"
          value={note}
          disabled={submit.isPending}
          onChange={(event) => {
            setNote(event.currentTarget.value);
          }}
        />
        <InputField
          label="Screenshot or log (optional)"
          type="file"
          accept=".png,.jpg,.jpeg,.txt,image/png,image/jpeg,text/plain"
          hint={`PNG, JPEG or plain text, at most ${formatSize(EVIDENCE_UPLOAD_LIMIT)}.`}
          disabled={submit.isPending}
          onChange={(event) => {
            setFile(event.currentTarget.files?.[0] ?? null);
          }}
        />
      </div>
      {validationError === null ? null : (
        <p role="alert" className="type-body-sm text-primary">
          {validationError}
        </p>
      )}
      {submit.isError ? (
        <p role="alert" className="type-body-sm text-primary">
          {errorDetail(submit.error)}
        </p>
      ) : null}
      <Button type="submit" variant="secondary" disabled={submit.isPending}>
        {submit.isPending ? "Recording result" : "Record result"}
      </Button>
    </form>
  );
}
