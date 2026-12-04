/// <reference types="vite/client" />
interface ImportMetaEnv {
  /** "1" = usa a API simulada (src/mocks) em vez do backend. */
  readonly VITE_API_MOCK?: string;
}
interface ImportMeta {
  readonly env: ImportMetaEnv;
}
