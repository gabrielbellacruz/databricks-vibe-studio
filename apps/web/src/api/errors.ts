import type { Problem } from "./types";

/** Erro da API no formato RFC 7807, com mensagem pronta para a UI (linguagem de negócio). */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail?: string;
  readonly problem?: Partial<Problem>;

  constructor(status: number, problem?: Partial<Problem>) {
    super(problem?.title || defaultTitle(status));
    this.name = "ApiError";
    this.status = status;
    this.code = problem?.code || `http_${status}`;
    this.detail = problem?.detail;
    this.problem = problem;
  }
}

function defaultTitle(status: number): string {
  if (status === 401) return "Sua sessão expirou. Recarregue a página para entrar de novo.";
  if (status === 403) return "Você não tem permissão para fazer isso.";
  if (status === 404) return "Não encontramos o que você procurava.";
  if (status === 409) return "Essa ação não pode ser feita agora.";
  if (status >= 500) return "Tivemos um problema do nosso lado. Tente novamente em instantes.";
  return "Não foi possível concluir a ação.";
}

/** Converte o retorno do openapi-fetch em dado ou lança ApiError. */
export function unwrap<T>(res: { data?: T; error?: unknown; response: Response }): T {
  if (res.error !== undefined || !res.response.ok) {
    const p = (res.error && typeof res.error === "object" ? res.error : undefined) as Partial<Problem> | undefined;
    throw new ApiError(res.response.status, p);
  }
  return res.data as T;
}

export interface UiError {
  title: string;
  detail?: string;
  /** Arquivos envolvidos (protected_path_changed, git_conflict). */
  paths?: string[];
  code?: string;
}

export function errorMessage(err: unknown): UiError {
  if (err instanceof ApiError) {
    const paths = Array.isArray(err.problem?.paths) ? err.problem.paths : undefined;
    return { title: err.message, detail: err.detail, code: err.code, ...(paths?.length ? { paths } : {}) };
  }
  if (err instanceof TypeError) {
    // fetch falhou antes de chegar à API (rede, VPN, servidor fora do ar).
    return { title: "Não conseguimos falar com o Vibe Studio.", detail: "Verifique sua conexão e tente de novo." };
  }
  if (err instanceof Error) return { title: "Não foi possível concluir a ação.", detail: err.message };
  return { title: "Não foi possível concluir a ação." };
}

/**
 * Erro de um campo do corpo: `errors[].field` do 422 ou, para códigos sem `field` que se referem a um
 * campo conhecido (ex.: 409 `slug_taken` → `slug`), o `detail` do Problem.
 */
const CODE_FIELD: Record<string, string> = { slug_taken: "slug" };
export function fieldError(err: unknown, field: string): string | undefined {
  if (!(err instanceof ApiError)) return undefined;
  const byField = err.problem?.errors?.find((e) => e.field === field)?.message;
  if (byField) return byField;
  return CODE_FIELD[err.code] === field ? (err.detail ?? err.message) : undefined;
}
export function errorFields(err: unknown): string[] {
  if (!(err instanceof ApiError)) return [];
  const fields = (err.problem?.errors ?? []).map((e) => e.field).filter((f): f is string => !!f);
  return CODE_FIELD[err.code] ? [...fields, CODE_FIELD[err.code]] : fields;
}
