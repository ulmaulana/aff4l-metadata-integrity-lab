/**
 * The part of Node's `process` that the configuration files read. Declared
 * here so the configs typecheck without adding @types/node.
 */
declare const process: {
  readonly env: Readonly<Record<string, string | undefined>>;
};
