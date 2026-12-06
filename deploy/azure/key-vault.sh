#!/usr/bin/env bash
# Manejo de secretos de PokéArena en Azure (Sprint 4).
#
# Crea el Azure Key Vault, guarda los secretos de la API y le da acceso de solo lectura a la
# identidad administrada del Container App. Así la API lee la cadena de conexión de PostgreSQL,
# la URL de Redis y la llave de los JWT sin que ninguna contraseña quede en el código, en la
# imagen de Docker ni en la configuración del Container App.
#
# Uso (con la CLI de Azure y una sesión abierta con `az login`):
#   export RG=rg-pokearena-prod LOCATION=eastus2 KV=kv-pokearena-prod APP=ca-pokearena-api
#   export DATABASE_URL='postgresql+psycopg://...' REDIS_URL='rediss://:...@...:6380/0'
#   export JWT_SECRET="$(openssl rand -base64 48)"
#   ./deploy/azure/key-vault.sh
#
# Para el ambiente de pruebas se repite con RG, KV y APP del ambiente de pruebas: cada ambiente
# tiene su propia bóveda y sus propios secretos.
set -euo pipefail

: "${RG:?Defina RG (grupo de recursos)}"
: "${LOCATION:?Defina LOCATION (región de Azure)}"
: "${KV:?Defina KV (nombre del Key Vault)}"
: "${APP:?Defina APP (nombre del Container App de la API)}"
: "${DATABASE_URL:?Defina DATABASE_URL}"
: "${REDIS_URL:?Defina REDIS_URL}"
: "${JWT_SECRET:?Defina JWT_SECRET (al menos 32 bytes)}"

echo "1. Key Vault con autorización por RBAC"
az keyvault create --name "$KV" --resource-group "$RG" --location "$LOCATION" \
  --enable-rbac-authorization true --retention-days 7 --output none
KV_ID=$(az keyvault show --name "$KV" --query id --output tsv)
KV_URL=$(az keyvault show --name "$KV" --query properties.vaultUri --output tsv)

echo "2. Permiso para que quien ejecuta el script escriba los secretos"
ME=$(az ad signed-in-user show --query id --output tsv)
az role assignment create --assignee-object-id "$ME" --assignee-principal-type User \
  --role "Key Vault Secrets Officer" --scope "$KV_ID" --output none || true

echo "3. Secretos (los nombres usan guiones: Key Vault no acepta '_')"
az keyvault secret set --vault-name "$KV" --name database-url --value "$DATABASE_URL" --output none
az keyvault secret set --vault-name "$KV" --name redis-url --value "$REDIS_URL" --output none
az keyvault secret set --vault-name "$KV" --name jwt-secret --value "$JWT_SECRET" --output none

echo "4. Identidad administrada del Container App con permiso de solo lectura"
az containerapp identity assign --name "$APP" --resource-group "$RG" --system-assigned \
  --output none
PRINCIPAL_ID=$(az containerapp show --name "$APP" --resource-group "$RG" \
  --query identity.principalId --output tsv)
az role assignment create --assignee-object-id "$PRINCIPAL_ID" \
  --assignee-principal-type ServicePrincipal --role "Key Vault Secrets User" \
  --scope "$KV_ID" --output none

echo "5. La API lee los secretos del Key Vault al arrancar"
az containerapp update --name "$APP" --resource-group "$RG" \
  --set-env-vars APP_ENV=production SECRETS_BACKEND=azure-keyvault "KEY_VAULT_URL=$KV_URL" \
  --remove-env-vars DATABASE_URL REDIS_URL JWT_SECRET --output none

echo "Listo: $APP lee database-url, redis-url y jwt-secret desde $KV_URL"
