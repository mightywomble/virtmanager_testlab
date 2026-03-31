resource "libvirt_network" "k8s" {
  name      = var.network_name
  mode      = "nat"
  addresses = [var.network_cidr]

  dns {
    enabled = true
  }

  dhcp {
    enabled = true
  }
}
