# Databricks Vibe Studio

Plataforma web conversacional ("vibe coding") para que **pessoas de negócio criem Databricks Apps sem
escrever código**, com a governança da equipe de tecnologia: cada app nasce num repositório GitHub com
padrão da empresa, passa por revisão técnica, é validado pelo negócio num ambiente de teste e só então
vai para produção.

```
 1 Começar          2 Construir              3 Revisão técnica      4 Validação do negócio     5 No ar
 ───────────        ─────────────────        ─────────────────      ──────────────────────     ─────────
 Área + projeto  →  Conversa com o        →  Pedido de revisão   →  App no ambiente de      →  App no
 Repositório        assistente, dados do     para a TI no GitHub    teste; o negócio           ambiente
 GitHub criado      Unity Catalog e prévia   (feature/vN →          aprova ou pede ajustes     oficial
 do modelo padrão   do app a cada mudança    release/vN)            (release/vN → staging)     (main → prod)
```

## O que vem neste repositório

| Caminho | Conteúdo |
|---|---|
| `apps/api` | Backend da plataforma (Python, FastAPI) |
| `apps/web` | Interface web (React + Vite), em português |
| `templates/app-template` | Modelo padrão dos apps gerados: Databricks AppKit, skills do assistente, testes, GitHub Actions (CI, staging, prod), Databricks Asset Bundle e Terraform |
| `contracts/` | Contrato da API (OpenAPI) e máquina de estados das 5 etapas |
| `databricks.yml`, `scripts/` | Instalação da plataforma como Databricks App |
| `infra/terraform` | Pool de service principals de deploy (opcional, admin da conta) |
| `infra/scripts/publicar-credencial.sh` | Liberação da publicação de cada projeto pela TI |
| `infra/docker`, `infra/monitoring` | Opção em contêiner (AWS) e alerta de auditoria |
| `docs/` | Documentação (abaixo) |

## Documentação

| Para quem | Guia |
|---|---|
| Quem decide | [Visão geral e arquitetura](docs/ARCHITECTURE.md) · [Segurança e governança](docs/SEGURANCA.md) |
| Quem instala (TI / plataforma) | [Pré-requisitos](docs/PRE-REQUISITOS.md) → [Instalação passo a passo](docs/INSTALACAO.md) → [Configuração](docs/CONFIGURACAO.md) · [Opção AWS (contêiner)](docs/INSTALACAO-AWS.md) |
| Quem opera e revisa (TI) | [Guia da equipe de tecnologia](docs/GUIA-DA-TI.md) |
| Quem cria apps (negócio) | [Guia do usuário](docs/GUIA-DO-USUARIO.md) |
| Quando algo dá errado | [Troubleshooting e problemas conhecidos](docs/TROUBLESHOOTING.md) |
| Quem desenvolve a plataforma | [Desenvolvimento local](docs/DESENVOLVIMENTO.md) |

## Instalação em 5 comandos (resumo)

Leia antes os [pré-requisitos](docs/PRE-REQUISITOS.md). O passo a passo completo, com o que cada comando
faz e como conferir, está em [docs/INSTALACAO.md](docs/INSTALACAO.md).

```bash
cp scripts/instalacao.env.example scripts/instalacao.env          # preencha (nada ali é segredo)
make preflight PROFILE=<perfil> CONFIG=scripts/instalacao.env      # confere o workspace
databricks secrets create-scope vibe-studio -p <perfil>            # se ainda não existir
databricks secrets put-secret vibe-studio github-token -p <perfil> # chave do GitHub App ou token
make deploy PROFILE=<perfil> TARGET=prod CONFIG=scripts/instalacao.env
```

## Princípios

- **GitHub é a fonte da verdade do código publicado.** A plataforma só implanta a prévia (dev); staging e
  produção são implantados pelo GitHub Actions do repositório de cada app.
- **Nenhum segredo em repositório.** Credenciais ficam no secret scope do Databricks; o deploy usa OIDC
  (workload identity federation), sem segredo de longa duração.
- **Cada pessoa vê só os dados que já pode ver.** Os apps leem o Unity Catalog com a permissão de quem
  os usa.
- **Linguagem de negócio na interface.** Termos técnicos (PR, branch, bundle) ficam em detalhes recolhidos.

## Escopo da v1

Somente **GitHub** (sem GitLab/Bitbucket) e **Databricks na AWS**. Sem multi-tenancy corporativo, billing
ou SSO avançado. Limitações e bugs conhecidos: [docs/TROUBLESHOOTING.md#problemas-conhecidos](docs/TROUBLESHOOTING.md#problemas-conhecidos).

## Licença

[Apache License 2.0](LICENSE).
