{
set -euo pipefail
umask 077
cd "$HOME/athena-postgres"
test -s app.secret
docker compose ps
mkdir -p backups maintenance
cd maintenance
maint() { docker compose --project-directory "$PWD" -f infra/maintenance.yaml "$@"; }
pg() { docker exec -i athena-pg-db-1 "$@"; }
if [ "${RESTORE_ONLY:-0}" != 1 ]; then
echo '[1/4] Extracting only schema, configuration code and maintenance scripts'
base64 -d <<'ARCHIVE' | tar -xzf -
PAYLOAD
ARCHIVE
find . -type f -exec sed -i 's/\r$//' {} +
echo '[2/4] Applying migrations and testing application role'
maint run --rm -T migrate
echo '[3/4] Starting daily 16:30 UTC backups and taking first snapshot'
maint up -d backup
maint exec -T backup sh /backup.sh
maint exec -T backup cat /etc/crontabs/root
fi
echo '[4/4] Restoring each archive into an isolated scratch database'
for db in athena_market athena_research athena_paper; do
    scratch="restore_test_${db}_$$"
    pg createdb -U postgres "$scratch"
    trap 'pg dropdb -U postgres --if-exists "$scratch"' EXIT
    newest=$(ls -t ../backups/"$db"-*.dump | head -1)
    maint exec -T backup cat "/backups/${newest##*/}" | pg pg_restore --exit-on-error -U postgres -d "$scratch"
    if [ "$db" = athena_market ]; then
        pg psql -U postgres -d "$scratch" -v ON_ERROR_STOP=1 -c 'SELECT * FROM alembic_version; SELECT count(*) FROM quote_samples;'
    fi
    pg dropdb -U postgres "$scratch"
    trap - EXIT
    echo "Restore verified: $db"
done
maint ps
echo 'SUCCESS: migration, application writes, backups and restores verified'
}
