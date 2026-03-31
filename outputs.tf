output "k8s_nodes" {
  description = "K8s cluster node details"
  value = {
    for key, node in libvirt_domain.k8s_nodes :
    node.name => {
      id        = node.id
      vcpu      = node.vcpu
      memory_mb = node.memory
    }
  }
}

output "rancher_node" {
  description = "Rancher node details"
  value = {
    id        = libvirt_domain.rancher.id
    name      = libvirt_domain.rancher.name
    vcpu      = libvirt_domain.rancher.vcpu
    memory_mb = libvirt_domain.rancher.memory
  }
}

output "network_info" {
  description = "Network configuration"
  value = {
    network_name = libvirt_network.k8s.name
    network_cidr = var.network_cidr
  }
}
