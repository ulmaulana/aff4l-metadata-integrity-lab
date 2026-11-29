import { useRef, useState, type SubmitEvent } from "react";
import { MissingCsrfTokenError } from "../../api/client";
import { useBuildContainer, useSamples, type BuildRequest } from "../../api/containers";
import type { HashAlgorithmValue, KeyType, SignatureChoice } from "../../api/types";
import { MIB, formatBytes, formatSize } from "../../lib/format";
import { Button } from "../ui/Button";
import { InputField } from "../ui/InputField";
import { SegmentedControl } from "../ui/SegmentedControl";
import { ErrorState, LoadingState } from "../ui/states";
import { AddedContainer } from "./AddedContainer";
import { KEY_TYPE_LABELS } from "./labels";

/** Evidence files the builder takes directly (the function's body limit; containers/build). */
export const BUILD_FILES_LIMIT = 3 * MIB;
/** Each PEM file of uploaded signing material. */
export const PEM_LIMIT = 64 * 1024;

type EvidenceChoice = "samples" | "files";
type HashChoice = "both" | "sha256" | "sha512";
type KeySource = "generate" | "upload";

const HASH_CHOICES: Readonly<Record<HashChoice, readonly HashAlgorithmValue[]>> = {
  both: ["sha256", "sha512"],
  sha256: ["sha256"],
  sha512: ["sha512"],
};

const evidenceOptions = [
  { value: "samples", label: "Bundled samples" },
  { value: "files", label: "My files" },
] as const;
const secondaryOptions = [
  { value: "on", label: "On" },
  { value: "off", label: "Off" },
] as const;
const hashOptions = [
  { value: "both", label: "Both" },
  { value: "sha256", label: "SHA-256" },
  { value: "sha512", label: "SHA-512" },
] as const;
const signatureOptions = [
  { value: "none", label: "None" },
  { value: "cms", label: "Detached CMS" },
  { value: "raw", label: "Raw signature" },
] as const satisfies readonly { value: SignatureChoice; label: string }[];
const keySourceOptions = [
  { value: "generate", label: "Generate a test chain" },
  { value: "upload", label: "Upload chain and key" },
] as const;
const keyTypeOptions = (Object.keys(KEY_TYPE_LABELS) as KeyType[]).map((value) => ({
  value,
  label: KEY_TYPE_LABELS[value],
}));

function fieldError(file: File | null, what: string): string | undefined {
  if (file === null || file.size <= PEM_LIMIT) return undefined;
  return `The ${what} is ${formatBytes(file.size)}; the limit is ${formatBytes(PEM_LIMIT)}.`;
}

/** Builds a reference container (PRD F2) from the bundled samples or the user's files. */
export function ContainerBuilderForm() {
  const build = useBuildContainer();
  const samples = useSamples();
  const [name, setName] = useState("");
  const [evidence, setEvidence] = useState<EvidenceChoice>("samples");
  const [files, setFiles] = useState<File[]>([]);
  const [secondary, setSecondary] = useState(true);
  const [hashes, setHashes] = useState<HashChoice>("both");
  const [signature, setSignature] = useState<SignatureChoice>("cms");
  const [keySource, setKeySource] = useState<KeySource>("generate");
  const [keyType, setKeyType] = useState<KeyType>("rsa-2048");
  const [chainPem, setChainPem] = useState<File | null>(null);
  const [keyPem, setKeyPem] = useState<File | null>(null);
  const [keyPassword, setKeyPassword] = useState("");
  // Remounts the key inputs, so no selected key file stays in the page after a build.
  const [keyFieldGeneration, setKeyFieldGeneration] = useState(0);
  const [formError, setFormError] = useState<string | null>(null);
  // The last request without its key, for Re-run; a key file is never kept.
  const lastRequest = useRef<BuildRequest | null>(null);

  const filesTotal = files.reduce((total, file) => total + file.size, 0);
  const filesError =
    evidence === "files" && filesTotal > BUILD_FILES_LIMIT
      ? `The files add up to ${formatSize(filesTotal, "up")}; the limit is ${formatSize(BUILD_FILES_LIMIT)}.`
      : undefined;
  const uploadsKey = signature !== "none" && keySource === "upload";
  const chainError = fieldError(chainPem, "certificate chain");
  const keyError = fieldError(keyPem, "private key");

  const forgetKey = () => {
    setKeyPem(null);
    setKeyPassword("");
    setKeyFieldGeneration((value) => value + 1);
  };

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (evidence === "files" && files.length === 0) {
      setFormError("Choose at least one evidence file, or use the bundled samples.");
      return;
    }
    if (uploadsKey && (chainPem === null || keyPem === null)) {
      setFormError("Choose both the PEM certificate chain and the PEM private key.");
      return;
    }
    if (filesError !== undefined || chainError !== undefined || keyError !== undefined) return;
    setFormError(null);
    const request: BuildRequest = {
      name,
      files: evidence === "files" ? files : [],
      secondary,
      hashAlgorithms: HASH_CHOICES[hashes],
      signature,
      keyType,
      chainPem: uploadsKey ? chainPem : null,
      keyPem: uploadsKey ? keyPem : null,
      keyPassword: uploadsKey ? keyPassword : "",
    };
    lastRequest.current = { ...request, keyPem: null, keyPassword: "" };
    build.mutate(request, { onSettled: forgetKey });
  };

  const rerun = () => {
    const previous = lastRequest.current;
    build.reset();
    if (previous === null) return;
    if (previous.chainPem !== null) {
      setFormError("Choose the private key again: it is not kept after a build.");
      return;
    }
    build.mutate(previous);
  };

  const sampleList = samples.data?.files ?? [];

  return (
    <div className="flex flex-col gap-md">
      <form noValidate onSubmit={onSubmit} className="flex flex-col items-start gap-lg">
        <InputField
          label="Name (optional)"
          maxLength={120}
          value={name}
          onChange={(event) => {
            setName(event.currentTarget.value);
          }}
          className="w-full max-w-96"
        />

        <fieldset className="flex flex-col gap-sm">
          <legend className="pb-xs type-label-md text-secondary">Evidence files</legend>
          <SegmentedControl
            label="Evidence files"
            options={evidenceOptions}
            value={evidence}
            onValueChange={setEvidence}
          />
          {evidence === "samples" ? (
            <ul aria-label="Bundled sample files" className="flex flex-col gap-xs">
              {sampleList.map((file) => (
                <li key={file.name} className="type-code-sm text-primary">
                  {file.name} <span className="text-secondary">({formatBytes(file.size)})</span>
                </li>
              ))}
            </ul>
          ) : (
            <InputField
              label="Files to put in the container"
              type="file"
              multiple
              hint={`At most ${formatSize(BUILD_FILES_LIMIT)} in all. Never real case evidence.`}
              {...(filesError === undefined ? {} : { error: filesError })}
              className="w-full max-w-96"
              onChange={(event) => {
                setFiles(Array.from(event.currentTarget.files ?? []));
              }}
            />
          )}
        </fieldset>

        <fieldset className="flex flex-col gap-sm">
          <legend className="pb-xs type-label-md text-secondary">Secondary metadata</legend>
          <SegmentedControl
            label="Secondary metadata"
            options={secondaryOptions}
            value={secondary ? "on" : "off"}
            onValueChange={(value) => {
              setSecondary(value === "on");
            }}
          />
        </fieldset>

        <fieldset className="flex flex-col gap-sm">
          <legend className="pb-xs type-label-md text-secondary">Hash file digests</legend>
          <SegmentedControl
            label="Hash file digests"
            options={hashOptions}
            value={hashes}
            onValueChange={setHashes}
          />
        </fieldset>

        <fieldset className="flex flex-col gap-sm">
          <legend className="pb-xs type-label-md text-secondary">Signature</legend>
          <SegmentedControl
            label="Signature"
            options={signatureOptions}
            value={signature}
            onValueChange={setSignature}
          />
        </fieldset>

        {signature === "none" ? null : (
          <fieldset className="flex w-full flex-col gap-sm">
            <legend className="pb-xs type-label-md text-secondary">Signing key</legend>
            <SegmentedControl
              label="Signing key"
              options={keySourceOptions}
              value={keySource}
              onValueChange={setKeySource}
            />
            {keySource === "generate" ? (
              <SegmentedControl
                label="Key type"
                options={keyTypeOptions}
                value={keyType}
                onValueChange={setKeyType}
              />
            ) : (
              <div key={keyFieldGeneration} className="flex w-full max-w-96 flex-col gap-md">
                <InputField
                  label="Certificate chain (PEM, leaf first)"
                  type="file"
                  accept=".pem,.crt,.cer"
                  {...(chainError === undefined ? {} : { error: chainError })}
                  onChange={(event) => {
                    setChainPem(event.currentTarget.files?.[0] ?? null);
                  }}
                />
                <InputField
                  label="Private key (PEM)"
                  type="file"
                  accept=".pem,.key"
                  hint="Read in memory, used once for this build and never stored."
                  {...(keyError === undefined ? {} : { error: keyError })}
                  onChange={(event) => {
                    setKeyPem(event.currentTarget.files?.[0] ?? null);
                  }}
                />
                <InputField
                  label="Key password (if the key is encrypted)"
                  type="password"
                  autoComplete="off"
                  value={keyPassword}
                  onChange={(event) => {
                    setKeyPassword(event.currentTarget.value);
                  }}
                />
              </div>
            )}
          </fieldset>
        )}

        {formError === null ? null : (
          <p role="alert" className="type-body-sm text-primary">
            {formError}
          </p>
        )}
        <Button type="submit" variant="primary" disabled={build.isPending}>
          Build container
        </Button>
      </form>

      <div role="status">
        {build.isPending ? <LoadingState label="Building the container" /> : null}
        {build.isSuccess ? <AddedContainer container={build.data} /> : null}
      </div>
      {build.isError ? (
        <ErrorState
          step="Building the container"
          detail={
            build.error instanceof MissingCsrfTokenError
              ? "Sign in to build containers."
              : build.error.message
          }
          retryLabel="Re-run build"
          onRetry={rerun}
        />
      ) : null}
    </div>
  );
}
