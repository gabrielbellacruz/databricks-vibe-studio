variable "databricks_account_id" {
  description = "ID da conta Databricks."
  type        = string
}

variable "account_profile" {
  description = "Perfil de conta no ~/.databrickscfg (null = variáveis de ambiente)."
  type        = string
  default     = null
}

variable "installation_id" {
  description = "Identificador curto da instalação (o mesmo VS_INSTALLATION_ID do instalador)."
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9]{4,12}$", var.installation_id))
    error_message = "installation_id: 4 a 12 caracteres [a-z0-9] (o mesmo VS_INSTALLATION_ID)."
  }
}

variable "platform_app_sp_application_id" {
  description = <<-EOT
    Application ID do service principal do app da plataforma (saída do instalador). Usado só para
    atribuí-lo (USER + workspace_access + databricks_sql_access) aos workspaces de staging/prod, para o
    preflight e a validação do warehouse da área. A plataforma
    NÃO recebe papel na conta: as federation policies são criadas pela TI (infra/scripts/publicar-credencial.sh).
  EOT
  type        = string
  default     = null
}

variable "assign_platform_sp_to_workspaces" {
  description = "Atribui o SP da plataforma (USER) aos workspaces de staging/prod para ler pré-requisitos (preflight)."
  type        = bool
  default     = true
}

variable "staging" {
  description = "Workspace de staging dos apps gerados."
  type = object({
    workspace_host = string
    workspace_id   = number
    profile        = optional(string)
    pool_size      = optional(number, 1)
    # Warehouses das áreas neste workspace: o SP da plataforma recebe platform_warehouse_permission (validação e URL)
    platform_warehouse_ids = optional(list(string), [])
  })
}

variable "prod" {
  description = "Workspace de produção dos apps gerados."
  type = object({
    workspace_host = string
    workspace_id   = number
    profile        = optional(string)
    pool_size      = optional(number, 1)
    # Warehouses das áreas neste workspace: o SP da plataforma recebe platform_warehouse_permission (validação e URL)
    platform_warehouse_ids = optional(list(string), [])
  })
}


variable "platform_warehouse_permission" {
  description = <<-EOT
    Permissão do SP da plataforma nos warehouses das áreas em workspaces de staging/prod (validação do
    warehouse e URL dos apps). Mínimo não medido isoladamente; a mensagem da API ("not authorized to use
    or monitor") indica que CAN_VIEW não basta. CAN_USE já serve se o grupo users tiver no warehouse.
  EOT
  type        = string
  default     = "CAN_MONITOR"
  validation {
    condition     = contains(["CAN_MONITOR", "CAN_USE"], var.platform_warehouse_permission)
    error_message = "platform_warehouse_permission: CAN_MONITOR (padrão) ou CAN_USE."
  }
}
