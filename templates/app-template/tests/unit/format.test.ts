import { describe, expect, test } from 'vitest';
import { formatarMoeda, formatarNumero, formatarPercentual, margem, paraNumero, somar } from '@/lib/format';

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

describe('valores em texto (como chegam da consulta em tempo de execução)', () => {
  test('somar não concatena textos', () => {
    const linhas = [{ receita: '65000.00' }, { receita: '72000' }, { receita: '850.5' }];
    expect(somar(linhas, (l) => l.receita)).toBeCloseTo(137850.5);
    expect(normalizar(formatarMoeda(somar(linhas, (l) => l.receita)))).toBe('R$ 137.851');
  });

  test('paraNumero: texto inválido, vazio e nulo viram 0', () => {
    expect(paraNumero('abc')).toBe(0);
    expect(paraNumero('')).toBe(0);
    expect(paraNumero(null)).toBe(0);
    expect(paraNumero(undefined)).toBe(0);
    expect(paraNumero('1e3')).toBe(1000);
  });

  test('margem e formatadores aceitam texto', () => {
    expect(margem('100', '60')).toBeCloseTo(0.4);
    expect(formatarNumero('1420')).toBe('1.420');
    expect(normalizar(formatarPercentual('0.3456'))).toBe('34,6%');
  });
});
