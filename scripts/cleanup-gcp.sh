#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# TradOps - Cleanup Script to stop GCP Free Trial credit burn when not in use
# ==============================================================================

export PROJECT_ID="gen-lang-client-0162269536"
export REGION="asia-south1"
export ZONE="asia-south1-a"
export CLUSTER_NAME="tradops-gke"
export REPO_NAME="tradops-repo"

gcloud config set project "${PROJECT_ID}"

echo "Deleting GKE cluster ${CLUSTER_NAME} in ${ZONE}..."
gcloud container clusters delete "${CLUSTER_NAME}" --zone="${ZONE}" --quiet

read -r -p "Also delete Artifact Registry repository ${REPO_NAME}? [y/N] " REPLY
if [[ "${REPLY}" =~ ^[Yy]$ ]]; then
  gcloud artifacts repositories delete "${REPO_NAME}" --location="${REGION}" --quiet
fi

echo "Cleanup complete."
