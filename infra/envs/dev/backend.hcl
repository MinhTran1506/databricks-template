# Remote state backend for the dev environment (values: layer 00 output state_backend.dev).
# The key is passed per layer:
#   terraform -chdir=infra/layers/<layer> init -backend-config=../../envs/dev/backend.hcl -backend-config="key=dev/<layer>.tfstate"
# Entra ID auth only (the storage account has no access keys). In CI also set ARM_USE_OIDC=true.

resource_group_name  = "<<FILL_ME>>" # e.g. rg-dp-shared-weu-001-tfstate
storage_account_name = "<<FILL_ME>>" # e.g. stdpsharedweu001tfst
container_name       = "tfstate-dev"
use_azuread_auth     = true
