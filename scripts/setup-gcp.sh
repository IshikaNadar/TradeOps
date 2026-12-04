#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# TradOps - End-to-End GCP Free Trial Setup Script
# Run this inside Google Cloud Shell (https://shell.cloud.google.com)
# ==============================================================================

export PROJECT_ID="gen-lang-client-0162269536"
export PROJECT_NUMBER="476381111833"
export REGION="asia-south1"
export ZONE="asia-south1-a"
export CLUSTER_NAME="tradops-gke"
export REPO_NAME="tradops-repo"
export SA_NAME="github-actions-deployer"

echo ">>> 1. Setting active GCP project to ${PROJECT_ID}..."
gcloud config set project "${PROJECT_ID}"

echo ">>> 2. Checking billing status (required for GKE & Artifact Registry)..."
BILLING_ENABLED=$(gcloud billing projects describe "${PROJECT_ID}" --format="value(billingEnabled)" 2>/dev/null || echo "false")
if [[ "${BILLING_ENABLED}" != "True" ]]; then
  echo "ERROR: Billing is not enabled on project ${PROJECT_ID}."
  echo "Go to https://console.cloud.google.com/billing/linkedaccount?project=${PROJECT_ID} and link your Free Trial billing account, then re-run this script."
  exit 1
fi

echo ">>> 3. Enabling required GCP APIs..."
gcloud services enable \
  container.googleapis.com \
  artifactregistry.googleapis.com \
  iam.googleapis.com \
  iamcredentials.googleapis.com

echo ">>> 4. Creating Artifact Registry repository (${REPO_NAME} in ${REGION})..."
if ! gcloud artifacts repositories describe "${REPO_NAME}" --location="${REGION}" >/dev/null 2>&1; then
  gcloud artifacts repositories create "${REPO_NAME}" \
    --repository-format=docker \
    --location="${REGION}" \
    --description="TradOps microservices container images"
else
  echo "Artifact Registry ${REPO_NAME} already exists, skipping."
fi

echo ">>> 5. Creating GKE Zonal cluster (${CLUSTER_NAME} in ${ZONE})..."
# Zonal cluster with 2x e2-standard-2 (4 vCPU total) stays safely inside GCP Free Trial 8-vCPU quota
if ! gcloud container clusters describe "${CLUSTER_NAME}" --zone="${ZONE}" >/dev/null 2>&1; then
  gcloud container clusters create "${CLUSTER_NAME}" \
    --zone="${ZONE}" \
    --num-nodes=2 \
    --machine-type=e2-standard-2 \
    --disk-type=pd-standard \
    --disk-size=40 \
    --enable-autoscaling --min-nodes=1 --max-nodes=3 \
    --release-channel=regular
else
  echo "GKE cluster ${CLUSTER_NAME} already exists, skipping."
fi

echo ">>> 6. Fetching GKE kubeconfig credentials..."
gcloud container clusters get-credentials "${CLUSTER_NAME}" --zone="${ZONE}"

echo ">>> 7. Creating Service Account for GitHub Actions CI..."
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
if ! gcloud iam service-accounts describe "${SA_EMAIL}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${SA_NAME}" \
    --display-name="GitHub Actions Artifact Registry Deployer"
fi

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/artifactregistry.writer" \
  --quiet

if [[ ! -f "gcp-sa-key.json" ]]; then
  gcloud iam service-accounts keys create gcp-sa-key.json \
    --iam-account="${SA_EMAIL}"
  echo "Created gcp-sa-key.json in current directory."
  echo "IMPORTANT: Copy its contents into GitHub Secret GCP_SA_KEY, then delete gcp-sa-key.json!"
fi

echo ">>> 8. Installing NGINX Ingress, ArgoCD, and Prometheus+Grafana via Helm..."
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx >/dev/null
helm repo add argo https://argoproj.github.io/argo-helm >/dev/null
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null
helm repo update

helm upgrade --install ingress-nginx ingress-nginx/ingress-nginx \
  --namespace ingress-nginx --create-namespace \
  --set controller.replicaCount=1

helm upgrade --install argocd argo/argo-cd \
  --namespace argocd --create-namespace \
  --set server.service.type=ClusterIP

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  --namespace monitoring --create-namespace \
  -f "${SCRIPT_DIR}/../helm/monitoring-values.yaml"

echo ">>> 9. Waiting for NGINX Ingress External IP..."
for i in $(seq 1 30); do
  INGRESS_IP=$(kubectl get svc -n ingress-nginx ingress-nginx-controller -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true)
  if [[ -n "${INGRESS_IP}" ]]; then
    break
  fi
  echo "Waiting for LoadBalancer IP... (${i}/30)"
  sleep 10
done

echo ""
echo "=============================================================================="
echo "GCP & GKE Platform Setup Complete!"
echo "=============================================================================="
echo "Project ID:       ${PROJECT_ID}"
echo "Artifact Registry: ${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO_NAME}"
echo "NGINX Ingress IP: ${INGRESS_IP:-<pending - run: kubectl get svc -n ingress-nginx>}"
echo ""
echo "Next steps:"
echo "1. Copy gcp-sa-key.json into GitHub Secret GCP_SA_KEY on IshikaNadar/TradeOps (then rm gcp-sa-key.json)."
echo "2. Trigger GitHub Actions on main so images push to Artifact Registry."
echo "3. Run: kubectl apply -f argocd/tradops-app.yaml -f monitoring/tradops-dashboard-cm.yaml"
echo "4. Open http://${INGRESS_IP:-<INGRESS_IP>}/ in your browser."
echo "=============================================================================="
