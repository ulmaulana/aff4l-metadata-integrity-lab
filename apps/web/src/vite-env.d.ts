interface ImportMetaEnv {
  /**
   * Origin that signed container and evidence uploads go to: the Supabase
   * project, for example https://abcdefgh.supabase.co (ADR 0005). Empty or
   * unset when uploads stay on the web's own origin (local storage backend).
   */
  readonly VITE_COVERAGE_STORAGE_ORIGIN?: string;
}
