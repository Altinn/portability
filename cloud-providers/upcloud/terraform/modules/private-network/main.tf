resource "upcloud_router" "poc" {
  name = "${var.name}-router"
}

resource "upcloud_network" "poc" {
  name   = "${var.name}-net"
  zone   = var.zone
  router = upcloud_router.poc.id

  ip_network {
    address            = var.cidr
    dhcp               = true
    dhcp_default_route = true
    family             = "IPv4"
  }
}

resource "upcloud_gateway" "nat" {
  count    = var.enable_nat ? 1 : 0
  name     = "${var.name}-nat"
  zone     = var.zone
  features = ["nat"]

  router {
    id = upcloud_router.poc.id
  }
}
