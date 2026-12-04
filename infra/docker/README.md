# Instalação em AWS (contêiner)

Alternativa ao Databricks Apps. Requer: ECS/Fargate (ou EKS) atrás de um **Application Load Balancer com
autenticação OIDC** (Cognito ou IdP corporativo), Postgres (RDS ou Lakebase) e um service principal
Databricks para as chamadas da plataforma.

| Variável | Valor |
|---|---|
| `VS_AUTH_MODE` | `alb_oidc` |
| `VS_ALB_REGION`, `VS_ALB_ARN` | Região e ARN do ALB (validação do JWT `x-amzn-oidc-data`) |
| `VS_DATABASE_URL` | `postgresql+psycopg://...` (senha via AWS Secrets Manager → env do task) |
| `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET` | SP da plataforma (Secrets Manager) |
| Demais `VS_*` | Iguais ao Databricks Apps (veja `scripts/instalacao.env.example`) |

Limitações em relação ao Databricks Apps: sem token OBO do usuário, então a navegação no Unity Catalog e as
amostras usam o SP da plataforma, que precisa de grants de leitura. Webhooks do GitHub podem substituir o
polling.

Build: `scripts/build-app.sh && docker build -f infra/docker/Dockerfile -t vibe-studio .`
