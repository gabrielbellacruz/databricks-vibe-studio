/** Formatação em pt-BR usada pelos componentes do app. */

const moeda = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL', maximumFractionDigits: 0 });
const inteiro = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 });
const percentual = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 1 });

/**
 * Valor numérico vindo de uma consulta. Colunas DECIMAL/BIGINT chegam como TEXTO em tempo de execução
 * (ex.: "65000.00"), mesmo com o tipo `number` em analytics.d.ts. Sempre converta com `paraNumero`.
 */
export type Numerico = number | string | null | undefined;

/** Converte para número; texto inválido, vazio ou nulo vira 0. */
export function paraNumero(valor: Numerico): number {
  if (valor === null || valor === undefined || valor === '') return 0;
  const n = typeof valor === 'number' ? valor : Number(valor);
  return Number.isFinite(n) ? n : 0;
}

export function formatarMoeda(valor: Numerico): string {
  return moeda.format(paraNumero(valor));
}

export function formatarNumero(valor: Numerico): string {
  return inteiro.format(paraNumero(valor));
}

export function formatarPercentual(valor: Numerico): string {
  return percentual.format(paraNumero(valor));
}

/** Soma um campo numérico de uma lista de linhas (aceita valores em texto). */
export function somar<T>(linhas: readonly T[], campo: (linha: T) => Numerico): number {
  return linhas.reduce((total, linha) => total + paraNumero(campo(linha)), 0);
}

/** Margem = (receita - despesas) / receita; 0 quando não há receita. */
export function margem(receita: Numerico, despesas: Numerico): number {
  const r = paraNumero(receita);
  return r > 0 ? (r - paraNumero(despesas)) / r : 0;
}
