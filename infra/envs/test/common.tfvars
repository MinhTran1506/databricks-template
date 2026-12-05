# Values shared by layers 10, 20 and 30 of the test environment.
# Every <<FILL_ME>> must be replaced; see docs/reference/configuration.md for each value.

subscription_id = "<<FILL_ME>>" # Azure subscription of the test environment (GUID)
prefix          = "dp"          # <<FILL_ME>> 2-5 lowercase chars, same in every environment
business_unit   = null          # optional, e.g. "bev" when several business units run their own platform
environment     = "test"
location        = "westeurope" # <<FILL_ME>> Azure region (must offer Databricks serverless)
location_short  = "weu"        # <<FILL_ME>> short code used in resource names
instance        = "001"

tags = {
  cost_center = "<<FILL_ME>>" # your cost center code
  owner       = "<<FILL_ME>>" # owning team (distribution list or team name, not a person)
}

data_classification = "internal"

# Same values as backend.hcl: layers 20/30 read the outputs of the layers below them.
state_backend = {
  resource_group_name  = "<<FILL_ME>>"
  storage_account_name = "<<FILL_ME>>"
  container_name       = "tfstate-test"
}
