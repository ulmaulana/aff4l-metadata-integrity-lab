export type HashAlgorithm = "sha256" | "sha512";

export const HASH_ALGORITHMS: readonly HashAlgorithm[] = ["sha256", "sha512"];

export const HASH_ALGORITHM_LABELS: Readonly<Record<HashAlgorithm, string>> = {
  sha256: "SHA-256",
  sha512: "SHA-512",
};

/** Hex characters in a digest of each algorithm. */
export const DIGEST_HEX_LENGTH: Readonly<Record<HashAlgorithm, number>> = {
  sha256: 64,
  sha512: 128,
};

/** Returns the algorithm for a URL value such as "sha512", or null when unknown. */
export function parseHashAlgorithm(value: string | null): HashAlgorithm | null {
  return value === "sha256" || value === "sha512" ? value : null;
}

/** Checks that `hex` is a digest of `algorithm`: hex characters of the right length. */
export function isDigestOf(hex: string, algorithm: HashAlgorithm): boolean {
  return hex.length === DIGEST_HEX_LENGTH[algorithm] && /^[0-9a-fA-F]+$/.test(hex);
}

/** Expands a hex digest into bits, most significant bit of each byte first. */
export function digestBits(hex: string): number[] {
  const bits: number[] = [];
  for (const char of hex) {
    const nibble = Number.parseInt(char, 16);
    for (let shift = 3; shift >= 0; shift -= 1) bits.push((nibble >> shift) & 1);
  }
  return bits;
}

/** Number of bit positions in which two equally long hex digests differ. */
export function countDifferingBits(a: string, b: string): number {
  if (a.length !== b.length)
    throw new RangeError("Digests of different lengths cannot be compared");
  const bitsA = digestBits(a);
  const bitsB = digestBits(b);
  return bitsA.reduce((count, bit, index) => count + (bit === bitsB[index] ? 0 : 1), 0);
}
