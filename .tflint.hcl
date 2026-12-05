# tflint configuration — run with `tflint --init && tflint --recursive` (pre-commit and CI do this).
config {
  call_module_type = "local"
}

plugin "terraform" {
  enabled = true
  preset  = "recommended"
}

# Azure-specific checks (invalid SKUs, VM sizes, locations, deprecated arguments).
plugin "azurerm" {
  enabled = true
  version = "0.30.0" # <<CHECK>> bump with Renovate/Dependabot when a newer ruleset supports azurerm 5.x
  source  = "github.com/terraform-linters/tflint-ruleset-azurerm"
}

rule "terraform_naming_convention" {
  enabled = true
  format  = "snake_case"
}

rule "terraform_documented_variables" {
  enabled = true
}

rule "terraform_documented_outputs" {
  enabled = true
}

rule "terraform_typed_variables" {
  enabled = true
}

rule "terraform_standard_module_structure" {
  enabled = true
}
