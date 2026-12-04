import { describe, expect, test } from 'vitest';
import { formatarMoeda, formatarNumero, formatarPercentual, margem, somar } from '@/lib/format';

const normalizar = (texto: string) => texto.replace(/\s/g, ' ');

describe('formatação pt-BR', () => {
  test('moeda em reais sem centavos', () => {
    expect(normalizar(formatarMoeda(1234567))).toBe('R$ 1.234.567');
  });

  test('número inteiro com separador de milhar', () => {
    expect(formatarNumero(1420)).toBe('1.420');
  });

  test('percentual com uma casa', () => {
    expect(normalizar(formatarPercentual(0.3456))).toBe('34,6%');
  });
});

describe('cálculos', () => {
  test('soma um campo das linhas', () => {
    expect(somar([{ v: 1 }, { v: 2 }, { v: 3 }], (l) => l.v)).toBe(6);
  });

  test('margem é zero sem receita', () => {
    expect(margem(0, 10)).toBe(0);
    expect(margem(100, 60)).toBeCloseTo(0.4);
  });
});
