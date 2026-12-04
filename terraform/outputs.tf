output "project_id" {
  value = var.project_id
}

output "artifact_registry_url" {
  value = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.tradops.repository_id}"
}

output "gke_cluster_name" {
  value = google_container_cluster.tradops.name
}

output "gke_get_credentials_cmd" {
  value = "gcloud container clusters get-credentials ${google_container_cluster.tradops.name} --zone=${var.zone} --project=${var.project_id}"
}

output "github_sa_key_json" {
  description = "Copy into GitHub Actions Secret GCP_SA_KEY"
  value       = base64decode(google_service_account_key.github_actions_key.private_key)
  sensitive   = true
}
