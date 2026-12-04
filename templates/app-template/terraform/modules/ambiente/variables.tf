variable "ambiente" {
  description = "staging | prod"
  type        = string
  validation {
    condition     = contains(["staging", "prod"], var.ambiente)
    error_message = "ambiente deve ser staging ou prod."
  }
}

variable "app_name" { type = string }
variable "app_slug" { type = string }
variable "databricks_account_id" { type = string }
variable "workspace_host" { type = string }
variable "workspace_id" { type = number }
variable "warehouse_id" { type = string }

variable "existing_service_principal" {
  description = "SP de deploy já existente na conta ({ id = ID numérico da conta, application_id }). null = criar um novo."
  type        = object({ id = string, application_id = string })
  default     = null
}

variable "oidc_subject" {
  description = "Subject aceito pela federation policy (repo:...:environment:<ambiente>)."
  type        = string
}

variable "github_repository" { type = string }
variable "manage_github_environment" { type = bool }

variable "branch_pattern" {
  description = "Única branch que pode implantar neste ambiente (deployment branch policy)."
  type        = string
}
