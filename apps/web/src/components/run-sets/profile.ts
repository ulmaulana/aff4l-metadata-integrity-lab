import { useCallback } from "react";
import { useLocation, useNavigate } from "react-router";
import type { PlanOut, Profile } from "../../api/run-sets";
import type { SignatureForm } from "../../api/types";
import { HASH_ALGORITHM_LABELS } from "../../lib/hash";

/** URL search parameter that carries the signature form on run set pages. */
export const SIGNATURE_PARAM = "signature";
/** URL search parameter that names the run opened below a matrix. */
export const RUN_PARAM = "run";

export const SIGNATURE_FORMS: readonly SignatureForm[] = ["cms", "raw"];

export const SIGNATURE_FORM_LABELS: Readonly<Record<SignatureForm, string>> = {
  cms: "Detached CMS",
  raw: "Raw signature",
};

/** The same names inside a sentence: "Coverage matrix, SHA-256, detached CMS". */
const SIGNATURE_FORM_PHRASES: Readonly<Record<SignatureForm, string>> = {
  cms: "detached CMS",
  raw: "raw signature",
};

export const signatureOptions = SIGNATURE_FORMS.map((value) => ({
  value,
  label: SIGNATURE_FORM_LABELS[value],
}));

export function parseSignatureForm(value: string | null): SignatureForm | null {
  return value === "cms" || value === "raw" ? value : null;
}

/** "SHA-256 · Detached CMS". */
export function profileLabel(profile: Profile): string {
  return `${HASH_ALGORITHM_LABELS[profile.hash_algorithm]} · ${SIGNATURE_FORM_LABELS[profile.signature_form]}`;
}

export function matrixCaption(profile: Profile): string {
  return `Coverage matrix, ${HASH_ALGORITHM_LABELS[profile.hash_algorithm]}, ${SIGNATURE_FORM_PHRASES[profile.signature_form]}`;
}

/** Signature forms that have a profile in the plan, in display order. */
export function planForms(plan: PlanOut): SignatureForm[] {
  return SIGNATURE_FORMS.filter((form) =>
    plan.profiles.some((profile) => profile.signature_form === form),
  );
}

/** A positive whole number from a URL value, or null. */
export function parseId(value: string | null | undefined): number | null {
  if (value === null || value === undefined || !/^[1-9]\d{0,15}$/.test(value)) return null;
  const id = Number(value);
  return Number.isSafeInteger(id) ? id : null;
}

/**
 * The signature form in the URL, else the first form the run set has, else
 * detached CMS. Changing it replaces the URL entry and keeps the fragment,
 * which carries a share link's token.
 */
export function useSignatureForm(
  available?: readonly SignatureForm[],
): [SignatureForm, (form: SignatureForm) => void] {
  const { pathname, search, hash } = useLocation();
  const navigate = useNavigate();
  const fromUrl = parseSignatureForm(new URLSearchParams(search).get(SIGNATURE_PARAM));
  const fallback = available?.[0] ?? "cms";
  const form = fromUrl ?? (available === undefined || available.includes("cms") ? "cms" : fallback);

  const setForm = useCallback(
    (next: SignatureForm) => {
      const params = new URLSearchParams(search);
      params.set(SIGNATURE_PARAM, next);
      void navigate({ pathname, search: `?${params.toString()}`, hash }, { replace: true });
    },
    [hash, navigate, pathname, search],
  );
  return [form, setForm];
}

/** The run named in the URL (`?run=<id>`), or null. */
export function useSelectedRun(): number | null {
  const { search } = useLocation();
  return parseId(new URLSearchParams(search).get(RUN_PARAM));
}

/** A link to the current page with `params` changed (null removes one); the fragment stays. */
export function hrefWith(
  location: { pathname: string; search: string; hash: string },
  params: Readonly<Record<string, string | null>>,
): string {
  const next = new URLSearchParams(location.search);
  for (const [key, value] of Object.entries(params)) {
    if (value === null) next.delete(key);
    else next.set(key, value);
  }
  const query = next.toString();
  return `${location.pathname}${query === "" ? "" : `?${query}`}${location.hash}`;
}
