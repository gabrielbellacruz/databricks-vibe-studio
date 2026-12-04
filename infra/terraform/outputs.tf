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
