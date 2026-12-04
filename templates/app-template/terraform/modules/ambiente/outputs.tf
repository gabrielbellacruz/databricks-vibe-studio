output "resumo" {
  value = {
    app                      = var.app_name
    workspace                = var.workspace_host
    service_principal_id     = local.sp_id
    service_principal_app_id = local.application_id
    oidc_subject             = var.oidc_subject
  }
}

# databricks_permissions é autoritativo (substituiria todas as permissões do warehouse
# compartilhado), por isso a concessão é feita com PATCH não destrutivo.
# CAN_USE basta para declarar o recurso sql_warehouse no app (validado no T3).
output "comando_warehouse" {
  value = "databricks permissions update warehouses ${var.warehouse_id} --host ${var.workspace_host} --json '{\"access_control_list\":[{\"service_principal_name\":\"${local.application_id}\",\"permission_level\":\"CAN_USE\"}]}'"
}

output "variaveis_environment" {
  description = "Variáveis para gravar no GitHub Environment deste ambiente (gh variable set --env ...)."
  value       = local.variaveis_github
}
