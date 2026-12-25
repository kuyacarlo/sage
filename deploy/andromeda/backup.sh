#!/usr/bin/env bash
set -euo pipefail
backup_dir="/home/kaoru/sage/backups"
mkdir -p "$backup_dir"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
tmp="$backup_dir/.sage-$stamp.dump.gz.tmp"
out="$backup_dir/sage-$stamp.dump.gz"
trap 'rm -f "$tmp"' ERR
podman exec sage-db pg_dump -U sage -d sage --format=custom --no-owner --no-privileges | gzip -9 > "$tmp"
mv "$tmp" "$out"
chmod 600 "$out"
find "$backup_dir" -type f -name 'sage-*.dump.gz' -mtime +14 -delete
echo "$out"
