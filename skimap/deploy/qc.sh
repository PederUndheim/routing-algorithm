#!/usr/bin/env bash
# Sets up the Azure side of the quality check app (Kvalitetssjekk av
# korridorer). Run it in Azure Cloud Shell (Bash), after the first image has
# been pushed by .github/workflows/deploy-qc-api.yml:
#
#   bash qc.sh storage                   the storage account users and feedback live in
#   QC_ACCESS_CODE=... bash qc.sh app    the container app; prints its address,
#                                        the admin key and the GitHub setting
#
# And afterwards:
#
#   QC_ACCESS_CODE=... bash qc.sh code   change the access code
#   bash qc.sh admin-key                 print the admin key again
#
# What ends up where (rg-skimap; the validation and consensus apps are not changed):
#   skimapkvalitet      this app's own storage account, ZRS, with blob
#                       versioning, 30-day soft delete and a delete lock.
#                       Tables kvalusers, kvalcurrent, kvalhistory; blob
#                       container snapshots
#   skimap-kvalitet     the API, in env-skimap: 0-2 replicas, stateless
#   skimap-data share   the validation app's track tiles (validation/tracks),
#                       mounted read-only the same way, served behind this
#                       app's code
set -euo pipefail

SUBSCRIPTION=04f64357-64cc-48b9-9dba-7517166a3326   # Azure for Students
LOCATION=swedencentral
RG=rg-skimap
STORAGE=${QC_STORAGE:-skimapkvalitet}               # globally unique
ENVIRONMENT=env-skimap
APP=skimap-kvalitet            # also named in .github/workflows/deploy-qc-api.yml
IMAGE=ghcr.io/pederundheim/skimap-kvalitet-api:latest
ORIGIN=https://pederundheim.github.io
SHARE=skimap-data

az account set --subscription "$SUBSCRIPTION"

connection_string() {
  az storage account show-connection-string -n "$STORAGE" -g "$RG" --query connectionString -o tsv
}

app_url() {
  echo "https://management.azure.com$(az group show -n "$RG" --query id -o tsv)/providers/Microsoft.App/containerApps/$APP?api-version=2024-03-01"
}

storage() {
  az storage account create -n "$STORAGE" -g "$RG" -l "$LOCATION" \
    --sku Standard_ZRS --kind StorageV2 --min-tls-version TLS1_2 \
    --allow-blob-public-access false -o none
  az storage account blob-service-properties update -n "$STORAGE" -g "$RG" \
    --enable-versioning true \
    --enable-delete-retention true --delete-retention-days 30 \
    --enable-container-delete-retention true --container-delete-retention-days 30 -o none
  az lock create --name keep-kvalitet-data --lock-type CanNotDelete \
    -g "$RG" --resource "$STORAGE" --resource-type Microsoft.Storage/storageAccounts -o none
  echo "Storage account $STORAGE ready (ZRS, versioning, soft delete, delete lock)."
}

existing_secret() {
  az containerapp secret show -n "$APP" -g "$RG" --secret-name "$1" --query value -o tsv 2>/dev/null || true
}

app() {
  : "${QC_ACCESS_CODE:?set QC_ACCESS_CODE to the code people will type}"
  local admin_key
  admin_key=$(existing_secret admin-key)
  [ -n "$admin_key" ] || admin_key=$(openssl rand -hex 24)

  # A direct ARM PUT, as for the other apps - see azure.sh for why.
  local spec=/tmp/skimap-kvalitet.json
  cat > "$spec" <<EOF
{
  "location": "$LOCATION",
  "properties": {
    "environmentId": "$(az containerapp env show -n "$ENVIRONMENT" -g "$RG" --query id -o tsv)",
    "workloadProfileName": "Consumption",
    "configuration": {
      "activeRevisionsMode": "Single",
      "ingress": {"external": true, "targetPort": 8000, "transport": "http"},
      "secrets": [
        {"name": "tables-connection", "value": "$(connection_string)"},
        {"name": "access-code", "value": "$QC_ACCESS_CODE"},
        {"name": "admin-key", "value": "$admin_key"}
      ]
    },
    "template": {
      "containers": [{
        "name": "$APP",
        "image": "$IMAGE",
        "resources": {"cpu": 0.25, "memory": "0.5Gi"},
        "env": [
          {"name": "QC_TABLES_CONNECTION", "secretRef": "tables-connection"},
          {"name": "QC_ACCESS_CODE", "secretRef": "access-code"},
          {"name": "QC_ADMIN_KEY", "secretRef": "admin-key"},
          {"name": "QC_ALLOWED_ORIGIN", "value": "$ORIGIN"},
          {"name": "QC_TRACKS_DIR", "value": "/app/tracks"}
        ],
        "probes": [{
          "type": "Startup",
          "httpGet": {"path": "/health", "port": 8000},
          "initialDelaySeconds": 2,
          "periodSeconds": 5,
          "failureThreshold": 12
        }],
        "volumeMounts": [
          {"volumeName": "data", "mountPath": "/app/tracks", "subPath": "validation/tracks"}
        ]
      }],
      "scale": {"minReplicas": 0, "maxReplicas": 2},
      "volumes": [{"name": "data", "storageType": "AzureFile", "storageName": "$SHARE"}]
    }
  }
}
EOF
  az rest --method put --url "$(app_url)" --body @"$spec" -o none
  rm -f "$spec"
  local state=""
  for _ in $(seq 60); do
    state=$(az rest --method get --url "$(app_url)" --query properties.provisioningState -o tsv)
    [ "$state" = "Succeeded" ] || [ "$state" = "Failed" ] && break
    sleep 10
  done
  echo "   provisioning: $state"

  local fqdn
  fqdn=$(az rest --method get --url "$(app_url)" --query properties.configuration.ingress.fqdn -o tsv)
  echo
  echo "API:        https://$fqdn   (check: curl https://$fqdn/health)"
  echo "Admin key:  $admin_key"
  echo "            keep it: qc_app.admin needs it as QC_ADMIN_KEY"
  echo
  echo "GitHub, Settings > Secrets and variables > Actions > Variables:"
  echo "  variable  QC_API_URL     https://$fqdn"
}

restart() {
  local revision
  revision=$(az containerapp show -n "$APP" -g "$RG" --query properties.latestRevisionName -o tsv)
  az containerapp revision restart -n "$APP" -g "$RG" --revision "$revision" -o none
}

set_code() {
  : "${QC_ACCESS_CODE:?set QC_ACCESS_CODE to the new code}"
  az containerapp secret set -n "$APP" -g "$RG" --secrets "access-code=$QC_ACCESS_CODE" -o none
  restart
  echo "Access code changed."
}

case "${1:-}" in
  storage) storage ;;
  app) app ;;
  code) set_code ;;
  admin-key) existing_secret admin-key ;;
  *) echo "usage: bash qc.sh storage|app|code|admin-key" >&2; exit 2 ;;
esac
