# PokéArena

Juego de cartas Pokémon por turnos simultáneos. Proyecto del curso CE-1116 (equipo Patriots).

**Sprint 1:** identidad de prueba, **Crear carta**, **Buscar carta** y **Crear ubicación**.

**Sprint 2:** **Inicio de sesión con proveedor** (Google, US 116), **Recibir colección inicial**
(US 123) y **Explorar el catálogo y mi colección** (US 124), con todos los criterios de aceptación
de éxito, error y alternos.

**Sprint 3:** **Crear deck** (US 125), **Buscar partida** clasificatoria (US 127), **Consultar y
cancelar la búsqueda** con bot después de 60 segundos (US 128) e **Iniciar partida** (US 129).

**Sprint 4:** **manejo de errores con logging** en todas las funcionalidades (consola o archivos
en un directorio dedicado), **manejo de secretos** con Azure Key Vault y **caché de Buscar
partida** en Redis.

## Levantar todo con un comando

Requisitos: Docker y Docker Compose.

```bash
cp .env.example .env        # opcional: cambiar secretos y administradores
docker compose up --build
```

| Qué | Dónde |
|---|---|
| Web de administración | http://localhost:8080 |
| API (Swagger) | http://localhost:8080/docs |
| Contrato OpenAPI | [`api/openapi.yaml`](api/openapi.yaml) |

Compose levanta PostgreSQL, Redis, las migraciones, **2 réplicas de la API** y Nginx como
balanceador (que además sirve la web). La respuesta trae el encabezado `X-Upstream` con la
réplica que atendió cada solicitud.

### Entrar con Google (US 116)
1. En Google Cloud Console cree un *ID de cliente de OAuth* de tipo aplicación web con el origen
   autorizado `http://localhost:8080`.
2. Ponga el Client ID en `.env` como `GOOGLE_CLIENT_ID=...` y levante con
   `docker compose up --build` (la web lo recibe al compilarse).
3. En la web aparece el botón **Iniciar sesión con Google**. La API valida el ID token de Google
   una sola vez (`POST /v1/auth/google`) y responde con su propia credencial; en el primer
   ingreso crea la cuenta (Elo 0) y entrega la colección inicial.

Sin `GOOGLE_CLIENT_ID` se puede seguir entrando con el usuario de prueba, que sigue exactamente el
mismo flujo (cuenta, colección inicial y credencial) y queda marcado como cuenta de prueba.

### Entrar como administrador
En la web, botón **Entrar como usuario de prueba** con el sujeto `admin-1`. El rol de
administrador se asigna por configuración (`ADMIN_SUBJECTS` en `.env`, sujetos de prueba o correos
de Google). Cualquier otro usuario entra como jugador: ve **Catálogo y mi colección** y recibe
`403` en las pantallas de administración.

Por API:

```bash
TOKEN=$(curl -s -X POST localhost:8080/v1/dev/tokens -H 'Content-Type: application/json' \
  -d '{"subject":"admin-1"}' | jq -r .access_token)

# Jugador: colección inicial y catálogo con lo que posee
curl localhost:8080/v1/me/collection -H "Authorization: Bearer $TOKEN"
curl "localhost:8080/v1/catalog?type=AGUA&cost_min=1&cost_max=3&owned=true" -H "Authorization: Bearer $TOKEN"

curl -X POST localhost:8080/v1/cards -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" \
  -F name=Pikachu -F cost=2 -F power=3 -F type=ELECTRICO -F rarity=COMUN \
  -F ability_code=HAB-000 -F image=@pikachu.png

curl "localhost:8080/v1/cards?name=pika&cost_min=1&cost_max=3" -H "Authorization: Bearer $TOKEN"
```

### Cargar 10.000 cartas de prueba

```bash
docker compose exec api python scripts/seed_cards.py 10000
```

## Desarrollo local sin Docker para la API

```bash
cd api
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
docker compose up -d postgres redis              # desde la raíz del repo
export DATABASE_URL=postgresql+psycopg://pokearena:pokearena@localhost:5432/pokearena
export ADMIN_SUBJECTS=admin-1
alembic upgrade head
uvicorn pokearena.main:app --reload             # http://localhost:8000/docs
```

Web en modo desarrollo (reenvía `/v1` a `localhost:8000`):

```bash
cd web && npm install && npm run dev            # http://localhost:5173
```

## Pruebas y calidad

Sin instalar Python, todo dentro de Docker (formato, lint, tipos, arquitectura y las 210 pruebas):

```bash
docker compose run --rm tests
```

Con Python local:

```bash
cd api
docker compose exec postgres psql -U pokearena -c "create database pokearena_test"   # una vez
export DATABASE_URL=postgresql+psycopg://pokearena:pokearena@localhost:5432/pokearena_test
pytest -q                     # 210 pruebas, incluidas las de 10.000 cartas
ruff format --check . && ruff check .
mypy
PYTHONPATH=src lint-imports   # pruebas de arquitectura (RNF-ARQ-04)
```

El mismo pipeline corre en GitHub Actions en cada PR (`.github/workflows/ci.yml`).

## Arquitectura

Monolito modular con arquitectura hexagonal (ADR-001 en la wiki, V4). Cada módulo tiene:

```
api/src/pokearena/
├─ shared/            configuración, secretos, logging, errores problem+json, idempotencia, BD
├─ identity/          cuentas, inicio de sesión con Google, credenciales propias (JWT) y roles
│  ├─ domain/ application/ infrastructure/ api/
├─ collection/        colección inicial, cubos y exploración del catálogo con lo que posee
│  ├─ domain/ application/ infrastructure/ api/
├─ gameplay/          decks, cola de búsqueda de rival, bot e inicio de partida
│  ├─ domain/ application/ infrastructure/ api/
└─ catalog/           cartas, habilidades y ubicaciones (fachada pública para otros módulos)
   ├─ domain/         reglas puras: valores permitidos, imágenes, efectos, búsqueda
   ├─ application/    casos de uso y puertos (interfaces)
   ├─ infrastructure/ PostgreSQL, Pillow, almacenamiento de imágenes
   └─ api/            rutas FastAPI y construcción de dependencias
```

`import-linter` verifica que el dominio no importe frameworks ni infraestructura, que se respeten
las capas y que los módulos solo se usen por su API pública.

## Decisiones relevantes del Sprint 1

| Tema | Decisión |
|---|---|
| Autenticación | La API solo acepta JWT emitidos por ella misma. En el Sprint 1 se obtienen con `POST /v1/dev/tokens`, que no existe con `APP_ENV=production` (hay una prueba que lo verifica). |
| 401 vs 403 | `unauthenticated` / `token-expired` (401) y `forbidden` (403), en `application/problem+json`. |
| Código de carta | `PKA-<TIPO>-<NNN>` con un contador por tipo bloqueado en la misma transacción del INSERT: dos administradores nunca reciben el mismo código y un fallo no consume números. Después de 999 sigue 1000. |
| Reintentos | Encabezado `Idempotency-Key` obligatorio. Redis devuelve la respuesta original al reintento (aunque llegue a otra réplica) y la columna única en PostgreSQL impide duplicados aunque se pierda Redis. |
| Imágenes | Validación con Pillow (formato real, 5 MB, proporción, resolución). La versión pequeña se genera en la misma solicitud con 3 intentos (ADR-002); si falla, la carta queda `FAILED`, no visible para jugadores, y se reintenta con `POST /v1/cards/{code}/image/retry`. |
| Búsqueda | Índice trigram sobre el nombre sin tildes, filtros combinables y paginación por cursor ordenada por (tipo, consecutivo): estable, sin repetidos ni omitidos. p95 de ~15 ms con 10.000 cartas en las pruebas. |
| Habilidades | Se siembra `HAB-000 Sin Habilidad`. Crear habilidad es del Sprint 2; las reglas de evolución (no a sí misma, sin ciclos) ya se validan al crear cartas. |

## Decisiones relevantes del Sprint 2

| Tema | Decisión |
|---|---|
| Inicio de sesión | `POST /v1/auth/google` valida el ID token con PyJWT y las llaves públicas de Google (firma, emisor, audiencia = `GOOGLE_CLIENT_ID`, expiración) **una sola vez**, y entrega un JWT propio de 15 minutos con el id de la cuenta como sujeto. Token inválido: `401 invalid-provider-token`; Google caído: `503 identity-provider-unavailable`; en ambos casos no se crea cuenta. |
| Una cuenta por identidad | La cuenta se asocia a `(proveedor, sujeto)`, no al correo. Esa pareja es la llave primaria de `player_identities` y se inserta con `ON CONFLICT DO NOTHING`: dos ingresos simultáneos crean una sola cuenta. Un segundo proveedor es solo otro adaptador del puerto `IdentityProvider`. |
| Identidad ↔ Colección | Identidad define el puerto `PlayerOnboarding` y Colección lo implementa; `main.py` (raíz de composición) los conecta. Ningún módulo importa al otro al revés (contratos de `import-linter`). |
| Colección inicial | 15 cartas Comunes distintas con imagen lista, elegidas en el servidor con `secrets.SystemRandom`, y 1,000 cubos. Billetera, cartas y primer movimiento de cubos se guardan en **una transacción** (unidad de trabajo): todo o nada. La llave primaria de `player_wallets` garantiza que se entregue exactamente una vez, aunque haya dos ingresos simultáneos. Si faltan Comunes o la entrega falla, el jugador entra igual y la recibe en un próximo ingreso. |
| Explorar catálogo | `GET /v1/catalog` usa la fachada del catálogo con paginación por cursor (10.000 cartas, p95 bajo 200 ms en las pruebas) y une en memoria las copias del jugador. `owned=true` pasa la colección como filtro al catálogo, así la paginación sigue siendo correcta. |
| Caché | Las páginas del catálogo general y la lista de Comunes se guardan en Redis 30 s (`CATALOG_CACHE_SECONDS`). La colección del jugador nunca se guarda en caché. Si Redis falla, se lee directo de PostgreSQL. |

## Decisiones relevantes del Sprint 3

| Tema | Decisión |
|---|---|
| Módulo Partidas | `gameplay/` sigue la misma arquitectura hexagonal que los demás: reglas puras en `domain/`, casos de uso y puertos en `application/`, PostgreSQL en `infrastructure/` y rutas, esquemas y `wiring.py` en `api/`. Usa Identidad, Colección y Catálogo solo por sus fachadas públicas (`*/api/public.py`); nunca lee sus tablas (contratos de `import-linter`). |
| Crear deck | 12 cartas distintas que el jugador posee y nombre único sin distinguir mayúsculas (`409 deck-name-taken`). Igual que Crear carta, exige `Idempotency-Key`: Redis devuelve la respuesta original al reintento y la restricción única `(player_id, idempotency_key)` impide duplicados aunque se pierda Redis. |
| Buscar partida | Mínimo 8 cubos y un deck válido. Un candado de transacción por jugador serializa sus solicitudes, `FOR UPDATE SKIP LOCKED` impide que dos emparejamientos elijan al mismo rival y los índices únicos parciales garantizan una sola búsqueda en espera y una sola partida activa. La ventana de Elo empieza en ±100 y crece 50 cada 15 s hasta ±500; el Elo se guarda en la búsqueda para no consultar la tabla de Identidad. |
| Estado y bot | Sin consultas durante 5 minutos la búsqueda expira. Después de 60 s se ofrece el bot (`bot_available`). Si la partida no se puede preparar, solo se deshace el emparejamiento (punto de guardado) y la búsqueda sigue en espera. |
| Iniciar partida | 3 ubicaciones con imagen lista (al menos 2 que admiten cartas, tomadas de la fachada del catálogo), mazos barajados con una semilla del servidor que se guarda con la partida, manos de 3, energía 2 y turnos de 30 s. `GET /v1/matches/{id}` nunca muestra el orden del deck ni la mano del rival. |

## Logs (Sprint 4)

| Variable | Valores | Por defecto |
|---|---|---|
| `LOG_OUTPUT` | `console` (salida estándar) o `file` (archivos) | `console` |
| `LOG_FORMAT` | `text` o `json` (una línea JSON por evento) | `text` en consola, `json` en archivos |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR` | `INFO` |
| `LOG_DIR` | directorio **solo para logs** | `/var/log/pokearena` en el contenedor |
| `LOG_RETENTION_DAYS` | días de archivos rotados que se guardan | `14` |

Para guardar los logs en archivos con Docker Compose:

```bash
LOG_OUTPUT=file docker compose up --build
# Cada réplica escribe ./logs/api-<contenedor>.log (JSON, rotado cada día)
```

Cada línea trae `correlation_id` (el mismo que la respuesta en `X-Correlation-Id`), el módulo que
la escribió y datos del evento (`card_code`, `player_id`, `search_id`, `match_id`, `status`,
`duration_ms`...). Nunca se registran tokens, correos, nombres ni secretos. En la web, los errores
5xx muestran ese código de seguimiento para que el jugador lo reporte.

## Secretos (Sprint 4)

`SECRETS_BACKEND` elige de dónde salen los secretos `database-url`, `redis-url`, `jwt-secret`,
`s3-access-key` y `s3-secret-key`:

| Valor | Uso | De dónde salen |
|---|---|---|
| `env` | desarrollo, CI | variables de entorno (`DATABASE_URL`, `JWT_SECRET`...), en local desde `.env` |
| `file` | contenedores con secretos montados | un archivo por secreto en `SECRETS_DIR` (`/run/secrets`) |
| `azure-keyvault` | Azure (pruebas y producción) | **Azure Key Vault** (`KEY_VAULT_URL`), con la identidad administrada del Container App |

`deploy/azure/key-vault.sh` crea la bóveda, guarda los secretos, activa la identidad administrada
del Container App, le da el rol *Key Vault Secrets User* (solo lectura) y quita los secretos de
sus variables de entorno. Con `APP_ENV=production` la API no arranca si `jwt-secret` es el de
desarrollo o mide menos de 32 bytes, o si falta `database-url`.

## Decisiones relevantes del Sprint 4

| Tema | Decisión |
|---|---|
| Estrategia de errores | Los módulos lanzan errores de dominio (`AppError`) y solo la capa HTTP (`shared/http.py`) los convierte en `problem+json`. Cada error se registra con un nivel según su causa: 4xx en `INFO`, 401/403 en `WARNING` (seguridad), 5xx en `ERROR` con la traza. PostgreSQL o Redis caídos responden `503 service-unavailable` con `Retry-After` en lugar de un `500`; el almacenamiento de imágenes caído responde `503 image-storage-unavailable` y no deja nada creado a medias. |
| Logging | `shared/logging_config.py` configura un solo manejador para toda la API (y para uvicorn) a partir de la configuración: consola o archivos JSON en un directorio dedicado, uno por réplica, con rotación diaria. Un `ContextVar` lleva el `correlation_id` de la solicitud a cada línea, aunque la escriba un caso de uso. |
| Secretos | Patrón estrategia (`SecretProvider`) con proveedores `env`, `file` y `azure-keyvault`, encadenados con las variables de entorno como respaldo. Key Vault se accede con `DefaultAzureCredential` (identidad administrada): no hay ninguna contraseña para llegar a la bóveda. Los campos secretos de `Settings` no salen en `repr()` y el log solo dice de qué proveedor salió cada secreto. |
| Caché de Buscar partida | Dos decoradores *cache-aside* en Redis, como el caché del catálogo del Sprint 2: (1) las ubicaciones de partida (`MATCH_LOCATIONS_CACHE_SECONDS`, 60 s), que se leían en cada búsqueda y en cada emparejamiento; (2) el estado **final** de cada búsqueda (`SEARCH_STATUS_CACHE_SECONDS`, 300 s), porque la web consulta cada 3 s y un estado `MATCHED`, `CANCELLED` o `EXPIRED` ya no cambia. Una búsqueda en espera, la cola y las partidas siempre se leen de PostgreSQL, que sigue siendo la fuente de verdad. Si Redis falla, todo funciona sin caché. |
