output "client_ids" {
  value = databricks_service_principal.deploy[*].application_id
}

output "sps" {
  value = [for sp in databricks_service_principal.deploy : { id = sp.id, application_id = sp.application_id, display_name = sp.display_name }]
}
