output "ambientes" {
  description = "Resumo por ambiente (sem segredos)."
  value = {
    staging = module.staging.resumo
    prod    = module.prod.resumo
  }
}

output "conceder_warehouse" {
  description = "Comandos (não destrutivos) para dar CAN_USE no warehouse aos SPs de deploy."
  value       = [module.staging.comando_warehouse, module.prod.comando_warehouse]
}

output "variaveis_environment" {
  description = "Grave nos GitHub Environments staging e prod (ex.: gh variable set NOME --env staging --body VALOR)."
  value = {
    staging = module.staging.variaveis_environment
    prod    = module.prod.variaveis_environment
  }
}
