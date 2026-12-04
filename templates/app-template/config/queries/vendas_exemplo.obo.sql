-- Consulta de exemplo (dados fictícios, não lê nenhuma tabela).
-- Arquivos *.obo.sql rodam com a permissão de quem abre o app (on-behalf-of-user).
-- Substitua por consultas às tabelas escolhidas no Vibe Studio.
-- @param ate_mes INT = 12
WITH vendas AS (
  SELECT * FROM VALUES
    ('Jan', 1, 65000, 45000, 850),
    ('Fev', 2, 72000, 48000, 920),
    ('Mar', 3, 78000, 52000, 1050),
    ('Abr', 4, 85000, 55000, 1180),
    ('Mai', 5, 92000, 58000, 1320),
    ('Jun', 6, 88000, 54000, 1250),
    ('Jul', 7, 95000, 60000, 1380),
    ('Ago', 8, 89000, 56000, 1290),
    ('Set', 9, 82000, 53000, 1150),
    ('Out', 10, 87000, 55000, 1220),
    ('Nov', 11, 93000, 59000, 1340),
    ('Dez', 12, 98000, 62000, 1420)
    AS t(mes, mes_num, receita, despesas, clientes)
)
SELECT mes, mes_num, receita, despesas, clientes
FROM vendas
WHERE mes_num <= :ate_mes
ORDER BY mes_num
