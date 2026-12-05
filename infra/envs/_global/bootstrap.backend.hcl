# Backend for layer 00 AFTER its first (local-state) apply. See infra/README.md "Bootstrap".
#   terraform -chdir=infra/layers/00-bootstrap init -migrate-state -backend-config=../../envs/_global/bootstrap.backend.hcl

resource_group_name  = "<<FILL_ME>>" # layer 00 output state_backend.global.resource_group_name
storage_account_name = "<<FILL_ME>>"
container_name       = "tfstate-global"
key                  = "_global/00-bootstrap.tfstate"
use_azuread_auth     = true
