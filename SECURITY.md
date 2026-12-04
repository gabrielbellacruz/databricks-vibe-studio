# Política de segurança

## Como reportar uma vulnerabilidade

**Não abra issue pública.** Use o reporte privado do GitHub: aba **Security → Report a vulnerability**
deste repositório (*private vulnerability reporting*). Inclua:

- o que você encontrou e onde (arquivo, rota da API, tela);
- como reproduzir;
- o impacto esperado (ex.: acesso a dados de outra área, vazamento de token, implantação sem aprovação).

Nunca envie segredos reais, tokens ou dados de clientes no reporte.

## Versões suportadas

| Versão | Suporte |
|---|---|
| `main` (v1.x) | Sim |

## Escopo

Plataforma (`apps/`), instalador (`scripts/`, `databricks.yml`, `infra/`) e o modelo de app
(`templates/app-template`). Os controles de segurança estão descritos em
[docs/SEGURANCA.md](docs/SEGURANCA.md).
