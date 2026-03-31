variable "ubuntu_image_source" {
  description = "Path or URL to the Ubuntu cloud image"
  type        = string
  default     = "https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img"
}

variable "libvirt_pool_path" {
  description = "Path to the libvirt storage pool"
  type        = string
  default     = "/var/lib/libvirt/images-k8s"
}

variable "k8s_nodes" {
  description = "Kubernetes master and worker nodes"
  type = map(object({
    name      = string
    vcpu      = number
    memory    = number
    disk_size = number
  }))
  default = {
    master = {
      name      = "k8smaster"
      vcpu      = 2
      memory    = 4096
      disk_size = 80
    }
    node1 = {
      name      = "k8snode1"
      vcpu      = 2
      memory    = 4096
      disk_size = 80
    }
    node2 = {
      name      = "k8snode2"
      vcpu      = 2
      memory    = 4096
      disk_size = 80
    }
  }
}

variable "rancher_node" {
  description = "Rancher node configuration"
  type = object({
    name      = string
    vcpu      = number
    memory    = number
    disk_size = number
  })
  default = {
    name      = "rancher"
    vcpu      = 4
    memory    = 8192
    disk_size = 120
  }
}

variable "network_name" {
  description = "Name of the libvirt network"
  type        = string
  default     = "k8s-network"
}

variable "network_cidr" {
  description = "CIDR for the libvirt network"
  type        = string
  default     = "192.168.123.0/24"
}
