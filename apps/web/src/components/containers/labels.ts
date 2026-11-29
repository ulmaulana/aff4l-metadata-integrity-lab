import type { CheckKind, ContainerOrigin, KeyType, MemberRole } from "../../api/types";

/** Sentence-case words for the API's enum values (DESIGN.md "Voice"). */

export const ORIGIN_LABELS: Readonly<Record<ContainerOrigin, string>> = {
  built: "Built",
  uploaded: "Uploaded",
  mutated: "Mutated",
};

export const MEMBER_ROLE_LABELS: Readonly<Record<MemberRole, string>> = {
  version: "Version",
  description: "Description",
  primary_metadata: "Primary metadata",
  secondary_metadata: "Secondary metadata",
  hash_file: "Hash file",
  signature: "Signature",
  certificate_chain: "Certificate chain",
  evidence: "Evidence",
  other: "Other",
};

export const CHECK_KIND_LABELS: Readonly<Record<CheckKind, string>> = {
  structure: "Structure",
  primary_hash: "Primary metadata digest",
  secondary_hash: "Secondary metadata digest",
  signature: "Signature",
  chain: "Certificate chain",
  stream_hash: "Stream digest",
};

export const KEY_TYPE_LABELS: Readonly<Record<KeyType, string>> = {
  "rsa-2048": "RSA 2048",
  "ecdsa-p256": "ECDSA P-256",
};
