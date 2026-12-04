# Infraestrutura da INSTALAÇÃO do Vibe Studio (aplicada uma vez por um admin da conta).
#
# Pool de service principals de deploy por ambiente (C5b): cada SP aceita até 20 federation
# policies (uma por repositório). Aqui:
#   - N SPs por ambiente (pool_size), atribuídos ao workspace como USER, com entitlements mínimos;
#   - (opcional) SP da plataforma atribuído aos workspaces de staging/prod (preflight).
# A plataforma não recebe papel na conta. Criar federation policies exige ADMIN DA CONTA, então quem
# libera cada projeto é a TI: infra/scripts/publicar-credencial.sh (ver infra/README.md).
# Os SPs não recebem segredo nem grants de Unity Catalog (os apps leem dados com OBO).

module "staging" {
  source = "./modules/pool"
  providers = {
    databricks.account   = databricks.account
    databricks.workspace = databricks.staging
  }
  ambiente                        = "staging"
  installation_id                 = var.installation_id
  databricks_account_id           = var.databricks_account_id
  workspace_id                    = var.staging.workspace_id
  pool_size                       = var.staging.pool_size
  platform_app_sp_application_id  = var.platform_app_sp_application_id
  assign_platform_sp_to_workspace = var.assign_platform_sp_to_workspaces
}

module "prod" {
  source = "./modules/pool"
  providers = {
    databricks.account   = databricks.account
    databricks.workspace = databricks.prod
  }
  ambiente                        = "prod"
  installation_id                 = var.installation_id
  databricks_account_id           = var.databricks_account_id
  workspace_id                    = var.prod.workspace_id
  pool_size                       = var.prod.pool_size
  platform_app_sp_application_id  = var.platform_app_sp_application_id
  assign_platform_sp_to_workspace = var.assign_platform_sp_to_workspaces
}
