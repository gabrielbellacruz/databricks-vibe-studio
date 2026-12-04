# Infraestrutura da INSTALAÇÃO do Vibe Studio (aplicada uma vez por um admin da conta).
#
# Pool de service principals de deploy por ambiente (C5b): cada SP aceita até 20 federation
# policies (uma por repositório). Aqui:
#   - N SPs por ambiente (pool_size), atribuídos ao workspace como USER, com entitlements mínimos;
#   - (opcional, por workspace) SP da plataforma atribuído aos workspaces de staging/prod como USER, com
#     workspace_access + databricks_sql_access, e comandos de permissão ≥ CAN_MONITOR nos warehouses das áreas: necessário
#     quando staging/prod estão em outro workspace (preflight, validação de warehouse, URL dos apps).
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
  workspace_host                  = var.staging.workspace_host
  platform_warehouse_ids          = var.staging.platform_warehouse_ids
  platform_warehouse_permission   = var.platform_warehouse_permission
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
  workspace_host                  = var.prod.workspace_host
  platform_warehouse_ids          = var.prod.platform_warehouse_ids
  platform_warehouse_permission   = var.platform_warehouse_permission
  pool_size                       = var.prod.pool_size
  platform_app_sp_application_id  = var.platform_app_sp_application_id
  assign_platform_sp_to_workspace = var.assign_platform_sp_to_workspaces
}
