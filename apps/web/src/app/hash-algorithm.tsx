import {
  createContext,
  use,
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useLocation, useNavigate } from "react-router";
import { parseHashAlgorithm, type HashAlgorithm } from "../lib/hash";

/** URL search parameter that carries the selected hash algorithm. */
export const HASH_PARAM = "hash";
export const DEFAULT_HASH_ALGORITHM: HashAlgorithm = "sha256";

interface HashAlgorithmContextValue {
  algorithm: HashAlgorithm;
  setAlgorithm: (algorithm: HashAlgorithm) => void;
}

const HashAlgorithmContext = createContext<HashAlgorithmContextValue | null>(null);

/**
 * Holds the SHA-256 / SHA-512 choice in app state and mirrors it in the `hash`
 * search parameter. A valid value in the URL (a shared link, back and forward)
 * wins; a missing or unknown value is replaced with the current choice. The URL
 * fragment is kept, because share links carry their token there.
 */
export function HashAlgorithmProvider({ children }: { children: ReactNode }) {
  const { pathname, search, hash } = useLocation();
  const navigate = useNavigate();
  const fromUrl = parseHashAlgorithm(new URLSearchParams(search).get(HASH_PARAM));
  const [algorithm, setAlgorithmState] = useState<HashAlgorithm>(fromUrl ?? DEFAULT_HASH_ALGORITHM);
  const [seenUrlValue, setSeenUrlValue] = useState(fromUrl);

  // Adopt a new valid URL value during render instead of in an effect.
  if (fromUrl !== seenUrlValue) {
    setSeenUrlValue(fromUrl);
    if (fromUrl !== null) setAlgorithmState(fromUrl);
  }

  const writeToUrl = useCallback(
    (next: HashAlgorithm) => {
      const params = new URLSearchParams(search);
      params.set(HASH_PARAM, next);
      void navigate({ pathname, search: `?${params.toString()}`, hash }, { replace: true });
    },
    [hash, navigate, pathname, search],
  );

  useEffect(() => {
    if (fromUrl !== algorithm) writeToUrl(algorithm);
  }, [algorithm, fromUrl, writeToUrl]);

  const setAlgorithm = useCallback(
    (next: HashAlgorithm) => {
      setAlgorithmState(next);
      writeToUrl(next);
    },
    [writeToUrl],
  );

  const value = useMemo(() => ({ algorithm, setAlgorithm }), [algorithm, setAlgorithm]);
  return <HashAlgorithmContext value={value}>{children}</HashAlgorithmContext>;
}

export function useHashAlgorithm(): HashAlgorithmContextValue {
  const value = use(HashAlgorithmContext);
  if (value === null) throw new Error("useHashAlgorithm must be used inside HashAlgorithmProvider");
  return value;
}
