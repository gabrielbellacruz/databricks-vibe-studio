variable "databricks_account_id" {
  description = "ID da conta Databricks (também é a audiência dos tokens OIDC do GitHub)."
  type        = string
}

variable "account_profile" {
  description = "Perfil do ~/.databrickscfg com acesso de admin à conta (null = variáveis de ambiente)."
  type        = string
  default     = null
}

variable "app_slug" {
  description = "Slug do app (igual a vibe.project.json → project.slug)."
  type        = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,19}$", var.app_slug))
    error_message = "app_slug: minúsculas, números e hífen, até 20 caracteres."
  }
}

variable "github_owner" {
  description = "Dono (usuário ou organização) do repositório no GitHub."
  type        = string
}

variable "github_repository" {
  description = "Nome do repositório do app no GitHub."
  type        = string
}

variable "github_oidc_ids" {
  description = <<-EOT
    IDs numéricos do dono e do repositório. Repositórios criados a partir de 15/07/2026 recebem
    tokens OIDC com subject no formato repo:<owner>@<owner_id>/<repo>@<repo_id>:environment:<env>.
    Obtenha com: gh api repos/<owner>/<repo> --jq '{owner_id: .owner.id, repo_id: .id}'
    Deixe null para o formato antigo repo:<owner>/<repo>:environment:<env>.
  EOT
  type = object({
    owner_id = number
    repo_id  = number
  })
  default = null
}

variable "manage_github_environments" {
  description = "Cria/atualiza os GitHub Environments (staging/prod), branch policies e variáveis do deploy."
  type        = bool
  default     = true
}

variable "staging" {
  description = "Workspace do ambiente de teste (staging)."
  type = object({
    workspace_host = string
    workspace_id   = number
    warehouse_id   = string
    profile        = optional(string)
    # Reutilizar um SP de deploy existente (ex.: um por área) em vez de criar um novo.
    existing_service_principal = optional(object({ id = string, application_id = string }))
  })
}

variable "prod" {
  description = "Workspace do ambiente oficial (prod)."
  type = object({
    workspace_host             = string
    workspace_id               = number
    warehouse_id               = string
    profile                    = optional(string)
    existing_service_principal = optional(object({ id = string, application_id = string }))
  })
}
