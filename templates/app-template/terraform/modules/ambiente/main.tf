locals {
  cria_sp        = var.existing_service_principal == null
  sp_id          = local.cria_sp ? databricks_service_principal.deploy[0].id : var.existing_service_principal.id
  application_id = local.cria_sp ? databricks_service_principal.deploy[0].application_id : var.existing_service_principal.application_id
}

# Service principal de deploy deste ambiente (nível de conta).
resource "databricks_service_principal" "deploy" {
  count        = local.cria_sp ? 1 : 0
  provider     = databricks.account
  display_name = "vibe-${var.app_slug}-deploy-${var.ambiente}"
}

# Acesso do SP ao workspace do ambiente (papel de usuário, sem admin).
resource "databricks_mws_permission_assignment" "workspace" {
  provider     = databricks.account
  workspace_id = var.workspace_id
  principal_id = local.sp_id
  permissions  = ["USER"]
}

# Entitlements mínimos no workspace (sem eles a API recusa: "This API is disabled for users
# without the databricks-sql-access or workspace-access ... entitlements").
resource "databricks_entitlements" "deploy" {
  provider              = databricks.workspace
  service_principal_id  = local.sp_id
  workspace_access      = true
  databricks_sql_access = true
  depends_on            = [databricks_mws_permission_assignment.workspace]
}

# Workload identity federation: aceita apenas tokens do GitHub Actions deste repositório
# rodando no GitHub Environment deste ambiente. Nenhum segredo é emitido.
resource "databricks_service_principal_federation_policy" "github" {
  provider             = databricks.account
  service_principal_id = local.sp_id
  policy_id            = "github-${var.ambiente}"
  description          = "GitHub Actions ${var.oidc_subject}"
  oidc_policy = {
    issuer    = "https://token.actions.githubusercontent.com"
    audiences = [var.databricks_account_id]
    subject   = var.oidc_subject
  }
}

# GitHub Environment com deployment branch policy (staging = release/*, prod = main).
resource "github_repository_environment" "this" {
  count               = var.manage_github_environment ? 1 : 0
  repository          = var.github_repository
  environment         = var.ambiente
  prevent_self_review = false
  can_admins_bypass   = false

  deployment_branch_policy {
    protected_branches     = false
    custom_branch_policies = true
  }
}

resource "github_repository_environment_deployment_policy" "branch" {
  count          = var.manage_github_environment ? 1 : 0
  repository     = var.github_repository
  environment    = github_repository_environment.this[0].environment
  branch_pattern = var.branch_pattern
}

locals {
  variaveis_github = {
    DATABRICKS_HOST           = var.workspace_host
    DATABRICKS_CLIENT_ID      = local.application_id
    DATABRICKS_WAREHOUSE_ID   = var.warehouse_id
    DATABRICKS_TOKEN_AUDIENCE = var.databricks_account_id
    VS_APP_NAME               = var.app_name
  }
}

resource "github_actions_environment_variable" "deploy" {
  for_each      = var.manage_github_environment ? local.variaveis_github : {}
  repository    = var.github_repository
  environment   = github_repository_environment.this[0].environment
  variable_name = each.key
  value         = each.value
}
