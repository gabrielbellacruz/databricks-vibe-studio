# Infraestrutura de implantação do app (arquivo protegido; aplicado pela TI).
#
# Para cada ambiente (staging e prod):
#   - service principal de deploy (ou reutiliza um existente) com acesso ao workspace;
#   - federation policy: o SP só aceita tokens OIDC do GitHub Actions deste repositório
#     rodando no GitHub Environment correspondente (sem segredos de longa duração);
#   - GitHub Environment com deployment branch policy (staging = release/*, prod = main)
#     e as variáveis lidas pelos workflows de deploy.
#
# Dados: o app consulta o Unity Catalog com a permissão de quem o usa (OBO), então nenhum
# GRANT de tabela é necessário aqui. Veja README.md para o caso de leitura com o SP do app.

locals {
  repo_subject_prefix = var.github_oidc_ids == null ? "repo:${var.github_owner}/${var.github_repository}" : "repo:${var.github_owner}@${var.github_oidc_ids.owner_id}/${var.github_repository}@${var.github_oidc_ids.repo_id}"
}

module "staging" {
  source = "./modules/ambiente"
  providers = {
    databricks.account   = databricks.account
    databricks.workspace = databricks.staging
    github               = github
  }

  ambiente                   = "staging"
  app_name                   = "${var.app_slug}-stg"
  app_slug                   = var.app_slug
  databricks_account_id      = var.databricks_account_id
  workspace_host             = var.staging.workspace_host
  workspace_id               = var.staging.workspace_id
  warehouse_id               = var.staging.warehouse_id
  existing_service_principal = var.staging.existing_service_principal
  oidc_subject               = "${local.repo_subject_prefix}:environment:staging"
  github_repository          = var.github_repository
  manage_github_environment  = var.manage_github_environments
  branch_pattern             = "release/*"
}

module "prod" {
  source = "./modules/ambiente"
  providers = {
    databricks.account   = databricks.account
    databricks.workspace = databricks.prod
    github               = github
  }

  ambiente                   = "prod"
  app_name                   = var.app_slug
  app_slug                   = var.app_slug
  databricks_account_id      = var.databricks_account_id
  workspace_host             = var.prod.workspace_host
  workspace_id               = var.prod.workspace_id
  warehouse_id               = var.prod.warehouse_id
  existing_service_principal = var.prod.existing_service_principal
  oidc_subject               = "${local.repo_subject_prefix}:environment:prod"
  github_repository          = var.github_repository
  manage_github_environment  = var.manage_github_environments
  branch_pattern             = "main"
}
