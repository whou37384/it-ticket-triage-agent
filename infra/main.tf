terraform {
  required_version = ">= 1.6.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

variable "project_id" {
  type        = string
  description = "Target Google Cloud project ID."
}

variable "region" {
  type        = string
  default     = "us-central1"
  description = "Google Cloud region for Artifact Registry and Cloud Run."
}

variable "image_uri" {
  type        = string
  description = "Container image URI built from the root Dockerfile."
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  required_apis = [
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "cloudtrace.googleapis.com",
    "dlp.googleapis.com",
    "logging.googleapis.com",
    "run.googleapis.com",
  ]
}

resource "google_project_service" "apis" {
  for_each           = toset(local.required_apis)
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "agents" {
  location      = var.region
  repository_id = "it-ticket-agents"
  format        = "DOCKER"
  depends_on    = [google_project_service.apis]
}

resource "google_service_account" "agent_runtime" {
  account_id   = "it-ticket-agent-sa"
  display_name = "IT Ticket Triage Agent Runtime SA"
}

resource "google_project_iam_member" "least_privilege" {
  for_each = toset([
    "roles/aiplatform.user",
    "roles/cloudtrace.agent",
    "roles/dlp.user",
    "roles/logging.logWriter",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.agent_runtime.email}"
}

resource "google_cloud_run_v2_service" "ticket_agent" {
  name     = "it-ticket-triage-agent"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.agent_runtime.email
    scaling {
      min_instance_count = 0
      max_instance_count = 5
    }
    containers {
      image = var.image_uri
      ports {
        container_port = 8080
      }
      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = "TRUE"
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = var.region
      }
      env {
        name  = "APP_ENV"
        value = "production"
      }
      env {
        name  = "LOG_FORMAT"
        value = "json"
      }
      env {
        name  = "ENABLE_CLOUD_DLP"
        value = "TRUE"
      }
      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
      }
      liveness_probe {
        http_get {
          path = "/health"
        }
      }
    }
  }

  depends_on = [google_project_service.apis, google_project_iam_member.least_privilege]
}

output "service_url" {
  value = google_cloud_run_v2_service.ticket_agent.uri
}
