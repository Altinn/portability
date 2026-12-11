# Dedicated runtime identity on the PoC-only Valkey service.
resource "upcloud_managed_database_user" "valkey_application" {
  count    = var.enable_valkey ? 1 : 0
  service  = module.valkey[0].service_id
  username = "correspondence_app"

  # The provider generates the password. Restrict destructive/admin commands;
  # dedicated PoC service allows all application keys and channels.
  valkey_access_control {
    categories = ["+@all", "-@dangerous"]
    commands   = ["+info"]
    keys       = ["*"]
    channels   = ["*"]
  }
}
