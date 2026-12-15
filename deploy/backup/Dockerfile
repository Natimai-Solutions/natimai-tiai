# Image of the db-backup service: that of the `db` service — same tag, hence a
# pg_dump of the same version as the server — plus `age`, the tool for the
# optional encryption of the dumps (BACKUP_ENCRYPT_RECIPIENT, see backup.sh and
# DEPLOYMENT.en.md, "Backups and restore").
#
# Installed here, once, from Alpine's signed repository — not at container
# start-up: the backup must depend neither on the network nor on a mirror on
# the day it runs. Built by `docker compose up` (or
# `docker compose build --pull db-backup`, which also refreshes the
# postgres:16-alpine base, see DEPLOYMENT.en.md, "Updating the server").
# The script itself is still mounted from the host (backup.sh), as before.
FROM postgres:16-alpine
RUN apk add --no-cache age && age --version
