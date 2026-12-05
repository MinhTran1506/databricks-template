# Remote state for account-wide singletons (layer 15) — layer 00 output state_backend.global.
#   terraform -chdir=infra/layers/15-account-global init -backend-config=../../envs/_global/backend.hcl -backend-config="key=_global/15-account-global.tfstate"

resource_group_name  = "<<FILL_ME>>"
storage_account_name = "<<FILL_ME>>"
container_name       = "tfstate-global"
use_azuread_auth     = true
