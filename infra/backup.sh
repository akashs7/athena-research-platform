#!/bin/sh
set -eu
umask 077
export PGHOST=db PGUSER=athena
PGPASSWORD=$(cat /run/secrets/app)
export PGPASSWORD
stamp=$(date -u +%Y%m%dT%H%M%SZ)
for db in athena_market athena_research athena_paper; do
    file=/backups/$db-$stamp.dump
    pg_dump -Fc -Z 6 -f "$file.partial" "$db"
    pg_restore -l "$file.partial" >/dev/null
    mv "$file.partial" "$file"
    echo "Backed up $db at $stamp"
done
find /backups -type f -name 'athena_*-*.dump' -mtime +29 -delete
