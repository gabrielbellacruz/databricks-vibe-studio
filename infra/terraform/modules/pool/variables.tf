variable "ambiente" { type = string }
variable "installation_id" { type = string }
variable "databricks_account_id" { type = string }
variable "workspace_id" { type = number }
variable "pool_size" {
  type = number
  validation {
    condition     = var.pool_size >= 1 && var.pool_size <= 50
    error_message = "pool_size entre 1 e 50 (cada SP atende até 20 repositórios)."
  }
}
variable "platform_app_sp_application_id" {
  type    = string
  default = null
}
variable "assign_platform_sp_to_workspace" {
  type    = bool
  default = true
}
variable "workspace_host" {
  type = string
}
variable "platform_warehouse_ids" {
  type    = list(string)
  default = []
}
variable "platform_warehouse_permission" {
  type    = string
  default = "CAN_MONITOR"
}
