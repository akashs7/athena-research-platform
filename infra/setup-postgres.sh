set -euo pipefail
umask 077
echo "[1/5] Connected to $(hostname). Checking Docker and existing services"
docker compose version
docker ps --format '{{.Names}} {{.Image}}'
df -h "$HOME"
mkdir "$HOME/athena-postgres"
cd "$HOME/athena-postgres"
echo "[2/5] Creating private credentials and persistent storage configuration"
openssl rand -hex 32 > admin.secret
openssl rand -hex 32 > app.secret
cat > compose.yaml <<'YAML'
name: athena-pg
services:
  db:
    image: postgres:17-alpine
    restart: unless-stopped
    environment:
      POSTGRES_PASSWORD_FILE: /run/secrets/admin
    secrets: [admin]
    volumes:
      - data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U postgres"]
      interval: 5s
      timeout: 3s
      retries: 20
secrets:
  admin:
    file: ./admin.secret
volumes:
  data:
YAML
echo "[3/5] Pulling PostgreSQL and waiting for readiness"
docker compose --progress plain up -d --wait --wait-timeout 120
echo "[4/5] Creating non-admin role and isolated databases"
docker compose exec -T db psql -U postgres -v ON_ERROR_STOP=1 <<SQL
CREATE ROLE athena LOGIN PASSWORD '$(cat app.secret)';
CREATE DATABASE athena_market OWNER athena;
CREATE DATABASE athena_research OWNER athena;
CREATE DATABASE athena_paper OWNER athena;
SQL
echo "[5/5] Testing password authentication and transactional writes"
for db in athena_market athena_research athena_paper; do
  cat app.secret | docker compose exec -T db sh -c 'read -r PGPASSWORD; export PGPASSWORD; psql -h 127.0.0.1 -U athena -d "$1" -v ON_ERROR_STOP=1 -c "SELECT current_database(), current_user; BEGIN; CREATE TABLE athena_probe(id integer); INSERT INTO athena_probe VALUES(1); ROLLBACK;"' sh "$db"
done
docker compose ps
echo "SUCCESS: PostgreSQL verified. No host ports published."
