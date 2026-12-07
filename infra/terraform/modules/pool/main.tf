resource "databricks_service_principal" "deploy" {
  count        = var.pool_size
  provider     = databricks.account
  display_name = "vibe-${var.installation_id}-deploy-${var.ambiente}-${count.index + 1}"
  # destroy/remoção APAGA o SP na conta (e as federation policies dele). O padrão do provider de conta é só
  # DESATIVAR (disable_as_user_deletion = true), o que deixa identidades órfãs na conta.
  disable_as_user_deletion = false
}

resource "databricks_mws_permission_assignment" "deploy" {
  count        = var.pool_size
  provider     = databricks.account
  workspace_id = var.workspace_id
  principal_id = databricks_service_principal.deploy[count.index].id
  permissions  = ["USER"]
}

# Mínimo para implantar apps (validado no T3): sem isso a API recusa com
# "This API is disabled for users without the ... workspace-access entitlements".
resource "databricks_entitlements" "deploy" {
  count                 = var.pool_size
  provider              = databricks.workspace
  service_principal_id  = databricks_service_principal.deploy[count.index].id
  workspace_access      = true
  databricks_sql_access = true
  depends_on            = [databricks_mws_permission_assignment.deploy]
}

# Preflight da plataforma no workspace (ler enable_obo_user_apps etc.).
data "databricks_service_principal" "platform" {
  count          = var.platform_app_sp_application_id != null && var.assign_platform_sp_to_workspace ? 1 : 0
  provider       = databricks.account
  application_id = var.platform_app_sp_application_id
}

resource "databricks_mws_permission_assignment" "platform" {
  count        = length(data.databricks_service_principal.platform)
  provider     = databricks.account
  workspace_id = var.workspace_id
  principal_id = data.databricks_service_principal.platform[0].id
  permissions  = ["USER"]
}

# Sem workspace_access a API recusa até leituras de settings ("disabled for users without the
# workspace-access entitlement"); sem databricks_sql_access, a validação do warehouse da área
# (GET /api/2.0/sql/warehouses/{id}) vira "não verificável". Sem admin.
resource "databricks_entitlements" "platform" {
  count                 = length(data.databricks_service_principal.platform)
  provider              = databricks.workspace
  service_principal_id  = data.databricks_service_principal.platform[0].id
  workspace_access      = true
  databricks_sql_access = true
  depends_on            = [databricks_mws_permission_assignment.platform]
}
