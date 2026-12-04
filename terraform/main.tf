provider "google" {
  project = var.project_id
  region  = var.region
}

data "google_client_config" "default" {}

locals {
  required_apis = [
    "container.googleapis.com",
    "artifactregistry.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
  ]
}

resource "google_project_service" "apis" {
  for_each           = toset(local.required_apis)
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "tradops" {
  project       = var.project_id
  location      = var.region
  repository_id = var.artifact_repo_name
  description   = "TradOps microservices container images"
  format        = "DOCKER"

  depends_on = [google_project_service.apis]
}

resource "google_container_cluster" "tradops" {
  name     = var.cluster_name
  project  = var.project_id
  location = var.zone

  # Allow clean one-command `terraform destroy`
  deletion_protection = false

  remove_default_node_pool = true
  initial_node_count       = 1

  release_channel {
    channel = "REGULAR"
  }

  depends_on = [google_project_service.apis]
}

resource "google_container_node_pool" "tradops_nodes" {
  name     = "tradops-nodes"
  project  = var.project_id
  location = var.zone
  cluster  = google_container_cluster.tradops.name

  initial_node_count = 2

  autoscaling {
    min_node_count = 1
    max_node_count = 3
  }

  node_config {
    machine_type = var.machine_type
    disk_type    = "pd-standard"
    disk_size_gb = 40

    oauth_scopes = [
      "https://www.googleapis.com/auth/cloud-platform",
    ]
  }
}

resource "google_service_account" "github_actions" {
  project      = var.project_id
  account_id   = "github-actions-deployer"
  display_name = "GitHub Actions Artifact Registry Deployer"

  depends_on = [google_project_service.apis]
}

resource "google_project_iam_member" "github_actions_ar_writer" {
  project = var.project_id
  role    = "roles/artifactregistry.writer"
  member  = "serviceAccount:${google_service_account.github_actions.email}"
}

resource "google_service_account_key" "github_actions_key" {
  service_account_id = google_service_account.github_actions.name
}
