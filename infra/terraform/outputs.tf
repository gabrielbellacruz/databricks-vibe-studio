output "VS_STAGING_DEPLOY_CLIENT_IDS" {
  description = "Para scripts/instalacao.env (applicationId:idNumérico)."
  value       = join(",", [for sp in module.staging.sps : "${sp.application_id}:${sp.id}"])
}

output "VS_PROD_DEPLOY_CLIENT_IDS" {
  description = "Para scripts/instalacao.env (applicationId:idNumérico)."
  value       = join(",", [for sp in module.prod.sps : "${sp.application_id}:${sp.id}"])
}

output "pool" {
  description = "SPs do pool (sem segredos)."
  value       = { staging = module.staging.sps, prod = module.prod.sps }
}

output "conceder_warehouses_plataforma" {
  description = "Comandos não destrutivos (PATCH) da permissão do SP da plataforma (padrão CAN_MONITOR) nos warehouses das áreas."
  value       = concat(module.staging.comandos_warehouse_plataforma, module.prod.comandos_warehouse_plataforma)
}
