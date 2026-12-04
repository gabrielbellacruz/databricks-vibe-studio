output "client_ids" {
  value = databricks_service_principal.deploy[*].application_id
}

output "sps" {
  value = [for sp in databricks_service_principal.deploy : { id = sp.id, application_id = sp.application_id, display_name = sp.display_name }]
}

# databricks_permissions é autoritativo (apagaria o ACL do warehouse compartilhado): concessão por PATCH.
output "comandos_warehouse_plataforma" {
  value = var.platform_app_sp_application_id == null ? [] : [
    for id in var.platform_warehouse_ids :
    "databricks permissions update warehouses ${id} --host ${var.workspace_host} --json '{\"access_control_list\":[{\"service_principal_name\":\"${var.platform_app_sp_application_id}\",\"permission_level\":\"${var.platform_warehouse_permission}\"}]}'"
  ]
}
