/** Formatação em pt-BR usada pelos componentes do app. */

const moeda = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL', maximumFractionDigits: 0 });
const inteiro = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 0 });
const percentual = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 1 });

export function formatarMoeda(valor: number): string {
  return moeda.format(valor);
}

export function formatarNumero(valor: number): string {
  return inteiro.format(valor);
}

export function formatarPercentual(valor: number): string {
  return percentual.format(valor);
}

/** Soma um campo numérico de uma lista de linhas. */
export function somar<T>(linhas: readonly T[], campo: (linha: T) => number): number {
  return linhas.reduce((total, linha) => total + campo(linha), 0);
}

/** Margem = (receita - despesas) / receita; 0 quando não há receita. */
export function margem(receita: number, despesas: number): number {
  return receita > 0 ? (receita - despesas) / receita : 0;
}
