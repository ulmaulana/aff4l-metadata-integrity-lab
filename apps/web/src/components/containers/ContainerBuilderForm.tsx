import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Link } from "react-router";
import * as api from "../../api/endpoints";
import type { ContainerOut } from "../../api/types";
import type { HashAlgorithm } from "../../lib/hash";
import { formatDigest, formatSize } from "../../lib/format";
import { errorDetail } from "../page/SignInPrompt";
import { Button } from "../ui/Button";
import { InputField } from "../ui/InputField";
import { SelectField } from "../ui/SelectField";
import { ErrorState } from "../ui/states";

export interface ContainerBuilderFormProps {
  onBuilt?: (container: ContainerOut) => void;
}

/** Reference container builder (PRD F2): bundled or uploaded files, hashes, optional signature. */
export function ContainerBuilderForm({ onBuilt }: ContainerBuilderFormProps) {
  const [name, setName] = useState("");
  const [signature, setSignature] = useState<"cms" | "raw" | "none">("cms");
  const [keyType, setKeyType] = useState<"ecdsa-p256" | "rsa-2048" | "ed25519">("ecdsa-p256");
  const [secondary, setSecondary] = useState(true);
  const [sha256, setSha256] = useState(true);
  const [sha512, setSha512] = useState(true);
  const [evidenceFiles, setEvidenceFiles] = useState<File[]>([]);
  const [chainPem, setChainPem] = useState<File | null>(null);
  const [keyPem, setKeyPem] = useState<File | null>(null);
  const [keyPassword, setKeyPassword] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: api.buildContainer,
    onSuccess: (created) => {
      setKeyPem(null);
      setKeyPassword("");
      onBuilt?.(created);
    },
  });

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const algorithms: HashAlgorithm[] = [];
    if (sha256) algorithms.push("sha256");
    if (sha512) algorithms.push("sha512");
    if (algorithms.length === 0) {
      setValidationError("Choose at least one hash algorithm.");
      return;
    }
    setValidationError(null);
    mutation.mutate({
      name,
      signature,
      keyType,
      secondary,
      hashAlgorithms: algorithms,
      files: evidenceFiles,
      chainPem,
      keyPem,
      keyPassword,
    });
  };

  return (
    <div className="flex flex-col gap-md">
      <p className="max-w-[72ch] type-body-sm text-secondary">
        Builds an AFF4-L v1.0 Alpha container from bundled sample files or uploaded files. Any
        uploaded private key is used once in memory for this build and never stored.
      </p>
      <form noValidate onSubmit={onSubmit} className="flex flex-col items-start gap-md">
        <div className="grid w-full max-w-192 grid-cols-1 gap-md md:grid-cols-2">
          <InputField
            label="Container name"
            placeholder="Reference container"
            value={name}
            disabled={mutation.isPending}
            onChange={(event) => {
              setName(event.currentTarget.value);
            }}
          />
          <SelectField
            label="Signature form"
            value={signature}
            disabled={mutation.isPending}
            onChange={(event) => {
              const value = event.currentTarget.value;
              if (value === "cms" || value === "raw" || value === "none") setSignature(value);
            }}
          >
            <option value="cms">Detached CMS</option>
            <option value="raw">Raw signature</option>
            <option value="none">Unsigned</option>
          </SelectField>
          {signature === "none" ? null : (
            <SelectField
              label="Generated test key"
              value={keyType}
              disabled={mutation.isPending}
              onChange={(event) => {
                const value = event.currentTarget.value;
                if (value === "ecdsa-p256" || value === "rsa-2048" || value === "ed25519") {
                  setKeyType(value);
                }
              }}
            >
              <option value="ecdsa-p256">ECDSA P-256</option>
              <option value="rsa-2048">RSA 2048</option>
              <option value="ed25519">Ed25519</option>
            </SelectField>
          )}
          <InputField
            label="Evidence files (optional)"
            type="file"
            multiple
            hint="Leave empty to use the bundled demonstration sample files."
            disabled={mutation.isPending}
            onChange={(event) => {
              setEvidenceFiles(Array.from(event.currentTarget.files ?? []));
            }}
          />
        </div>

        <fieldset className="flex flex-wrap gap-lg">
          <legend className="sr-only">Metadata options</legend>
          <label className="inline-flex items-center gap-sm type-body-sm text-primary">
            <input
              type="checkbox"
              checked={sha256}
              disabled={mutation.isPending}
              onChange={(event) => {
                setSha256(event.currentTarget.checked);
              }}
            />
            SHA-256 hash
          </label>
          <label className="inline-flex items-center gap-sm type-body-sm text-primary">
            <input
              type="checkbox"
              checked={sha512}
              disabled={mutation.isPending}
              onChange={(event) => {
                setSha512(event.currentTarget.checked);
              }}
            />
            SHA-512 hash
          </label>
          <label className="inline-flex items-center gap-sm type-body-sm text-primary">
            <input
              type="checkbox"
              checked={secondary}
              disabled={mutation.isPending}
              onChange={(event) => {
                setSecondary(event.currentTarget.checked);
              }}
            />
            Include secondary store (information.turtle.2)
          </label>
        </fieldset>

        {signature === "none" ? null : (
          <details className="w-full max-w-192">
            <summary className="cursor-pointer type-label-md text-secondary hover:text-primary">
              Use your own PEM certificate chain and key (optional)
            </summary>
            <div className="mt-md grid grid-cols-1 gap-md md:grid-cols-3">
              <InputField
                label="Certificate chain (PEM)"
                type="file"
                accept=".pem,.cer,.crt"
                disabled={mutation.isPending}
                onChange={(event) => {
                  setChainPem(event.currentTarget.files?.[0] ?? null);
                }}
              />
              <InputField
                label="Private key (PEM)"
                type="file"
                accept=".pem,.key"
                disabled={mutation.isPending}
                onChange={(event) => {
                  setKeyPem(event.currentTarget.files?.[0] ?? null);
                }}
              />
              <InputField
                label="Key password"
                type="password"
                value={keyPassword}
                disabled={mutation.isPending}
                onChange={(event) => {
                  setKeyPassword(event.currentTarget.value);
                }}
              />
            </div>
          </details>
        )}

        {validationError === null ? null : (
          <p role="alert" className="type-body-sm text-primary">
            {validationError}
          </p>
        )}

        <Button type="submit" variant="primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Building container" : "Build container"}
        </Button>
      </form>

      {mutation.isSuccess ? (
        <p role="status" className="type-body-md text-primary">
          Built{" "}
          <Link
            to={`/containers/${String(mutation.data.id)}`}
            className="underline underline-offset-2"
          >
            {mutation.data.display_name}
          </Link>{" "}
          ({formatSize(mutation.data.size)}), digest{" "}
          <code className="type-code-sm break-words">{formatDigest(mutation.data.digest)}</code>
        </p>
      ) : null}

      {mutation.isError ? (
        <ErrorState
          step="Building container"
          detail={errorDetail(mutation.error)}
          retryLabel="Build container"
          onRetry={() => {
            mutation.reset();
          }}
        />
      ) : null}
    </div>
  );
}
