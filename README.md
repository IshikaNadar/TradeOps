# TradOps — Zerodha-Style Microservices on GKE (Single Repo + Terraform)

End-to-end Kubernetes microservices project pre-configured for:
- **GitHub Account**: `https://github.com/IshikaNadar` (single repo: `tradops`)
- **GCP Account**: `ishunadarishika54@gmail.com`
- **GCP Project ID**: `gen-lang-client-0162269536` (`476381111833`)
- **Region / Zone**: `asia-south1` / `asia-south1-a` (zonal GKE cluster tuned for Free Trial 8-vCPU quota)

## Architecture

```text
GitHub (IshikaNadar/tradops) ──► GitHub Actions ──► Artifact Registry ──► ArgoCD ──► GKE (tradops-gke)
                                                                                       │
Monitoring: Prometheus ──► Grafana ◄── /metrics ──────────────────── NGINX Ingress ───┴─► Microservices
```

## Deploy & Destroy with Terraform (Recommended)

Everything (GCP APIs, Artifact Registry, GKE cluster, GitHub Actions SA, NGINX Ingress, ArgoCD, `kube-prometheus-stack`, ArgoCD `Application`, and Grafana dashboard) is managed by Terraform in `terraform/` so you can create or destroy the entire stack cleanly.

### 1. Push this single repository to GitHub (`IshikaNadar/tradops`)
Create an empty repo named `tradops` under `https://github.com/IshikaNadar`, then run:
```bash
git init
git add .
git commit -m "feat: initial TradOps GKE platform with Terraform"
git branch -M main
git remote add origin https://github.com/IshikaNadar/tradops.git
git push -u origin main
```

### 2. Provision everything on GCP (`terraform apply`)
Open [Google Cloud Shell](https://shell.cloud.google.com/?project=gen-lang-client-0162269536) (already logged into `ishunadarishika54@gmail.com`, with `terraform`, `gcloud`, and `kubectl` pre-installed):
```bash
git clone https://github.com/IshikaNadar/tradops.git
cd tradops/terraform
terraform init
terraform apply -auto-approve
```
*(Or use `./scripts/setup-gcp.sh` if you prefer pure `gcloud` + `helm`.)*

### 3. Add GitHub Actions Secret (`GCP_SA_KEY`) & Trigger CI/CD
In Cloud Shell inside `tradops/terraform`:
```bash
terraform output -raw github_sa_key_json
```
Copy the printed JSON into **GitHub (`IshikaNadar/tradops`) → Settings → Secrets and variables → Actions → New repository secret**:
- Name: `GCP_SA_KEY`
- Value: the JSON output above

Then trigger **GitHub Actions** (re-run the workflow or push a commit under `services/`). GitHub Actions will build all 5 images, push them to Artifact Registry, and commit the new image tags to `k8s/overlays/prod/kustomization.yaml` so ArgoCD automatically deploys them to GKE.

### 4. Open TradOps, ArgoCD, and Grafana
```bash
gcloud container clusters get-credentials tradops-gke --zone=asia-south1-a --project=gen-lang-client-0162269536
kubectl get svc -n ingress-nginx ingress-nginx-controller
```
- **TradOps UI**: `http://<EXTERNAL-IP>/` (Sign in with `ishunadarishika54@gmail.com` / `tradops123`)
- **ArgoCD UI**:
  ```bash
  kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d; echo
  kubectl port-forward svc/argocd-server -n argocd 8080:443
  ```
- **Grafana UI** (`admin` / `tradops-admin-change-me`):
  ```bash
  kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80
  ```

### 5. Destroy Everything Cleanly (`terraform destroy`)
Whenever you want to stop Free Trial credit usage and tear down all GCP + Kubernetes resources:
```bash
cd tradops/terraform
terraform destroy -auto-approve
```
*(If you deployed via `setup-gcp.sh` instead of Terraform, run `./scripts/cleanup-gcp.sh`.)*
