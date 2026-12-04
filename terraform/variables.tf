variable "project_id" {
  description = "GCP Project ID"
  type        = string
  default     = "gen-lang-client-0162269536"
}

variable "region" {
  description = "GCP Region for Artifact Registry"
  type        = string
  default     = "asia-south1"
}

variable "zone" {
  description = "GCP Zone for Zonal GKE cluster (keeps Free Trial vCPU usage low)"
  type        = string
  default     = "asia-south1-a"
}

variable "cluster_name" {
  description = "GKE cluster name"
  type        = string
  default     = "tradops-gke"
}

variable "artifact_repo_name" {
  description = "Artifact Registry Docker repository name"
  type        = string
  default     = "tradops-repo"
}

variable "machine_type" {
  description = "GKE node machine type"
  type        = string
  default     = "e2-standard-2"
}

variable "github_repo_url" {
  description = "Single GitHub repository URL for TradOps source and GitOps manifests"
  type        = string
  default     = "https://github.com/IshikaNadar/TradeOps.git"
}
