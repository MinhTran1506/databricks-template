variable "prefix" {
  description = "Short organisation/platform prefix used in every resource name (2-5 lowercase alphanumerics). <<FILL_ME>> e.g. \"dp\"."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,4}$", var.prefix))
    error_message = "prefix must be 2-5 lowercase alphanumerics starting with a letter."
  }
}

variable "business_unit" {
  description = "Optional business unit / domain code inserted after the prefix (lowercase alphanumerics, max 10). Use it only when several business units get their own Azure resources in the same environment."
  type        = string
  default     = null

  validation {
    condition     = var.business_unit == null || can(regex("^[a-z][a-z0-9]{1,9}$", var.business_unit))
    error_message = "business_unit must be 2-10 lowercase alphanumerics starting with a letter."
  }
}

variable "environment" {
  description = "Environment code (e.g. dev, test, uat, prod, shared). Lowercase alphanumerics, 2-6 characters."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,5}$", var.environment))
    error_message = "environment must be 2-6 lowercase alphanumerics starting with a letter."
  }
}

variable "location_short" {
  description = "Short Azure region code (e.g. weu = West Europe, neu = North Europe, sea = Southeast Asia). 2-4 lowercase letters/digits."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9]{2,4}$", var.location_short))
    error_message = "location_short must be 2-4 lowercase alphanumerics."
  }
}

variable "instance" {
  description = "Instance number, used to run two copies of the same environment side by side (e.g. during a re-platform)."
  type        = string
  default     = "001"

  validation {
    condition     = can(regex("^[0-9]{2,3}$", var.instance))
    error_message = "instance must be 2-3 digits."
  }
}
