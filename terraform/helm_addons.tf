provider "helm" {
  kubernetes {
    host                   = "https://${google_container_cluster.tradops.endpoint}"
    token                  = data.google_client_config.default.access_token
    cluster_ca_certificate = base64decode(google_container_cluster.tradops.master_auth[0].cluster_ca_certificate)
  }
}

resource "helm_release" "ingress_nginx" {
  name             = "ingress-nginx"
  repository       = "https://kubernetes.github.io/ingress-nginx"
  chart            = "ingress-nginx"
  namespace        = "ingress-nginx"
  create_namespace = true
  wait             = true
  timeout          = 600

  set {
    name  = "controller.replicaCount"
    value = "1"
  }

  depends_on = [google_container_node_pool.tradops_nodes]
}

resource "helm_release" "argocd" {
  name             = "argocd"
  repository       = "https://argoproj.github.io/argo-helm"
  chart            = "argo-cd"
  namespace        = "argocd"
  create_namespace = true
  wait             = true
  timeout          = 600

  set {
    name  = "server.service.type"
    value = "ClusterIP"
  }

  depends_on = [google_container_node_pool.tradops_nodes]
}

resource "helm_release" "kube_prometheus_stack" {
  name             = "kube-prometheus-stack"
  repository       = "https://prometheus-community.github.io/helm-charts"
  chart            = "kube-prometheus-stack"
  namespace        = "monitoring"
  create_namespace = true
  wait             = true
  timeout          = 600

  values = [
    file("${path.module}/../helm/monitoring-values.yaml")
  ]

  depends_on = [google_container_node_pool.tradops_nodes]
}

resource "helm_release" "tradops_bootstrap" {
  name      = "tradops-bootstrap"
  chart     = "${path.module}/../helm/tradops-bootstrap"
  namespace = "argocd"
  wait      = true
  timeout   = 300

  set {
    name  = "repoURL"
    value = var.github_repo_url
  }

  depends_on = [
    helm_release.ingress_nginx,
    helm_release.argocd,
    helm_release.kube_prometheus_stack,
  ]
}
