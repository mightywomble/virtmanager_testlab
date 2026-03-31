# Cloud-init configuration for Ubuntu VMs
resource "libvirt_cloudinit_disk" "commoninit" {
  for_each = merge(var.k8s_nodes, { rancher = var.rancher_node })

  name = "${each.value.name}-cloudinit.iso"
  pool = libvirt_pool.ubuntu.name
  user_data = templatefile("${path.module}/cloud-init/user-data.yml", {
    hostname = each.value.name
  })
  network_config = templatefile("${path.module}/cloud-init/network-config.yml", {})
}

resource "libvirt_volume" "ubuntu_base" {
  name   = "ubuntu-noble-base.qcow2"
  pool   = libvirt_pool.ubuntu.name
  source = var.ubuntu_image_source
  format = "qcow2"
}


# Create storage pool for VMs
resource "libvirt_pool" "ubuntu" {
  name = "ubuntu-pool"
  type = "dir"
  path = var.libvirt_pool_path
}

# K8s Master and Worker Nodes
resource "libvirt_domain" "k8s_nodes" {
  for_each = var.k8s_nodes

  name      = each.value.name
  memory    = each.value.memory
  vcpu      = each.value.vcpu
  running   = true
  autostart = true

  cpu {
    mode = "host-passthrough"
  }

  disk {
    volume_id = libvirt_volume.k8s_disk[each.key].id
  }

  cloudinit = libvirt_cloudinit_disk.commoninit[each.key].id

  network_interface {
    network_id     = libvirt_network.k8s.id
    addresses      = [cidrhost(var.network_cidr, 10 + index(keys(var.k8s_nodes), each.key))]
    wait_for_lease = false
  }

  graphics {
    type        = "spice"
    listen_type = "address"
    autoport    = true
  }

  console {
    type        = "pty"
    target_type = "serial"
    target_port = "0"
  }

  depends_on = [
    libvirt_pool.ubuntu,
    libvirt_network.k8s
  ]
}

# Rancher Node
resource "libvirt_domain" "rancher" {
  name      = var.rancher_node.name
  memory    = var.rancher_node.memory
  vcpu      = var.rancher_node.vcpu
  running   = true
  autostart = true

  cpu {
    mode = "host-passthrough"
  }

  disk {
    volume_id = libvirt_volume.rancher_disk.id
  }

  cloudinit = libvirt_cloudinit_disk.commoninit["rancher"].id

  network_interface {
    network_id     = libvirt_network.k8s.id
    addresses      = [cidrhost(var.network_cidr, 20)]
    wait_for_lease = false
  }

  graphics {
    type        = "spice"
    listen_type = "address"
    autoport    = true
  }

  console {
    type        = "pty"
    target_type = "serial"
    target_port = "0"
  }

  depends_on = [
    libvirt_pool.ubuntu,
    libvirt_network.k8s
  ]
}

# Volumes for K8s nodes
resource "libvirt_volume" "k8s_disk" {
  for_each       = var.k8s_nodes
  name           = "${each.value.name}-disk.qcow2"
  pool           = libvirt_pool.ubuntu.name
  base_volume_id = libvirt_volume.ubuntu_base.id
  size           = each.value.disk_size * 1024 * 1024 * 1024
  format         = "qcow2"
}

# Volume for Rancher node
resource "libvirt_volume" "rancher_disk" {
  name           = "${var.rancher_node.name}-disk.qcow2"
  pool           = libvirt_pool.ubuntu.name
  base_volume_id = libvirt_volume.ubuntu_base.id
  size           = var.rancher_node.disk_size * 1024 * 1024 * 1024
  format         = "qcow2"
}
