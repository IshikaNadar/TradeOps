# TradeOps — Advanced Multi-Namespace Microservices on GKE

# TradeOps demonstrates:
Terraform Infrastructure as Code
GKE Deployment
GitHub Actions CI/CD
ArgoCD GitOps
Kubernetes HPA, PDB & Network Policies
Prometheus & Grafana Monitoring
RMS-backed Order Validation

End-to-end Kubernetes microservices project pre-configured for:
- **GitHub Repository**: `https://github.com/IshikaNadar/TradeOps`
- **GCP Account**: `ishunadarishika54@gmail.com`
- **GCP Project ID**: `gen-lang-client-0162269536` (`476381111833`)
- **Region / Zone**: `asia-south1` / `asia-south1-a` (zonal GKE cluster tuned for Free Trial 8-vCPU quota)

## Architecture

- **7 Microservices across 2 Active Application Namespaces**:
  - `tradops`: `web-ui`, `auth-service`, `market-service`, `order-service`, `portfolio-service`, `postgres`, `redis`
  - `tradops-compliance`: `risk-audit-service` (pre-trade RMS + audit ledger), `watchlist-service` (saved watchlists + alerts)
- **Production K8s Controls**:
  - Horizontal Pod Autoscalers (`HPA`) on all backend microservices
  - Pod Disruption Budgets (`PDB`) on `order-service`, `auth-service`, and `postgres`
  - `NetworkPolicy` restricting PostgreSQL & Redis access to authorized pods/namespaces
  - NGINX Ingress rate limiting (`limit-rps: 25`) sharing **1 GCP External LoadBalancer IP**
  - Dual ArgoCD `Application`s (`tradops` & `tradops-compliance`) with `prune` + `selfHeal`
  - Cross-namespace Prometheus `ServiceMonitor`s + 6-panel Grafana dashboard

## Deploy & Destroy with Terraform

### 1. Provision everything on GCP (`terraform apply`)
Open [Google Cloud Shell](https://shell.cloud.google.com/?project=gen-lang-client-0162269536) (`ishunadarishika54@gmail.com`):
```bash
git clone https://github.com/IshikaNadar/TradeOps.git
cd TradeOps/terraform
terraform init
terraform apply -auto-approve
```

### 2. Add GitHub Actions Secret (`GCP_SA_KEY`) & Trigger CI/CD
In Cloud Shell inside `TradeOps/terraform`:
```bash
terraform output -raw github_sa_key_json
```
Add `GCP_SA_KEY` under **GitHub (`IshikaNadar/TradeOps`) → Settings → Secrets and variables → Actions**, then run the **`TradOps CI/CD to GCP Artifact Registry & GitOps`** workflow.

### 3. Open TradeOps, ArgoCD, and Grafana
```bash
gcloud container clusters get-credentials tradops-gke --zone=asia-south1-a --project=gen-lang-client-0162269536
kubectl get pods -n tradops
kubectl get pods -n tradops-compliance
kubectl get hpa -A
kubectl get svc -n ingress-nginx ingress-nginx-controller
```
Open `http://<EXTERNAL-IP>/` (`ishunadarishika54@gmail.com` / `tradops123`).

### 4. Destroy Everything Cleanly (`terraform destroy`)
```bash
cd ~/TradeOps/terraform
terraform destroy -auto-approve
```
