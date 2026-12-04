terraform {
  required_version = ">= 1.6"

  required_providers {
    databricks = {
      source                = "databricks/databricks"
      version               = "~> 1.146"
      configuration_aliases = []
    }
    github = {
      source  = "integrations/github"
      version = "~> 6.13"
    }
  }
}

# Conta Databricks (service principals e federation policies).
# Autenticação pelo ambiente/perfil de quem aplica (ex.: DATABRICKS_CONFIG_PROFILE ou
# `databricks auth login --host https://accounts.cloud.databricks.com --account-id ...`).
provider "databricks" {
  alias      = "account"
  host       = "https://accounts.cloud.databricks.com"
  account_id = var.databricks_account_id
  profile    = var.account_profile
}

provider "databricks" {
  alias   = "staging"
  host    = var.staging.workspace_host
  profile = var.staging.profile
}

provider "databricks" {
  alias   = "prod"
  host    = var.prod.workspace_host
  profile = var.prod.profile
}

# GitHub: token em GITHUB_TOKEN (ex.: `export GITHUB_TOKEN=$(gh auth token)`).
provider "github" {
  owner = var.github_owner
}
