# Instalação em AWS (contêiner)

> **Estado: experimental, não validado na v1.** O Dockerfile e esta configuração existem, mas a imagem
> não foi construída nem testada pelo time. A forma suportada é o [Databricks Apps](INSTALACAO.md).

Alternativa para quem precisa rodar a plataforma fora do Databricks Apps, por exemplo em ECS/Fargate ou
EKS atrás de um **Application Load Balancer (ALB) com autenticação OIDC** (Cognito ou o IdP da empresa).

## Diferenças em relação ao Databricks Apps

| Tema | Databricks Apps | Contêiner (AWS) |
|---|---|---|
| Login | Proxy do Databricks Apps | ALB com OIDC. A plataforma valida a assinatura do JWT `x-amzn-oidc-data` (ES256, chave pública regional, `signer` = ARN do ALB) |
| Acesso a dados | Token do usuário (OBO): cada um vê o que pode | **Sem OBO**: navegação no UC e amostras usam o SP da plataforma, que precisa de grants de leitura. Avalie o impacto |
| Credenciais | Injetadas pelo Databricks Apps | SP da plataforma e banco via AWS Secrets Manager → variáveis do task |
| Banco | Lakebase (recurso do app) | Postgres (RDS ou Lakebase) via `VS_DATABASE_URL` |
| Apps gerados | Iguais | Iguais: prévias, staging e prod continuam no Databricks Apps |

## Passos

1. Atenda aos [pré-requisitos](PRE-REQUISITOS.md) de Databricks e GitHub, crie o template, a credencial
   do GitHub e o pool de deploy ([passos 2 a 4 e 7 da instalação](INSTALACAO.md)).
2. Crie um **service principal** para a plataforma no workspace, com as mesmas permissões do SP do app
   ([SEGURANCA.md](SEGURANCA.md#identidades-e-permissões)) e leitura no UC das áreas.
3. Construa a imagem:

   ```bash
   scripts/build-app.sh
   docker build -f infra/docker/Dockerfile -t vibe-studio .
   ```

   A imagem usa `python:3.12-slim`, usuário não root, dependências com hash (`--require-hashes`) e
   healthcheck em `/api/health`.
4. Publique a imagem no ECR e crie o serviço (ECS/Fargate) atrás de um ALB HTTPS com ação
   `authenticate-oidc`. O ALB deve ser o **único** ingress (security group).
5. Configure as variáveis:

   | Variável | Valor |
   |---|---|
   | `VS_AUTH_MODE` | `alb_oidc` |
   | `VS_ALB_REGION`, `VS_ALB_ARN` | Região e ARN do ALB |
   | `VS_DATABASE_URL` | `postgresql+psycopg://...` (senha pelo Secrets Manager) |
   | `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET` | SP da plataforma (Secrets Manager) |
   | `VS_GITHUB_APP_PRIVATE_KEY` ou `VS_GITHUB_TOKEN` | Credencial do GitHub (Secrets Manager) |
   | Demais `VS_*` | Iguais ao Databricks Apps ([CONFIGURACAO.md](CONFIGURACAO.md#5-variáveis-da-instalação)) |

6. Confira `GET /api/health` e `GET /api/config` pelo ALB.

Nunca use `VS_AUTH_MODE=dev` exposto à rede.
