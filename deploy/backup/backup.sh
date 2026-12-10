#!/bin/sh
# Daily backup of the Tia'i database — runs in the `db-backup` container
# (the `db` image plus `age`, see Dockerfile; hence a pg_dump of the right
# version), writes to deploy/backups/ on the host through the /backups mount.
#
# Cycle: one dump at start-up (so right after every `docker compose up`,
# including before an upgrade), then one every 24 h. Retention is set by
# BACKUP_KEEP_DAYS — the purge happens ONLY if today's dump succeeded: an
# unreachable database must never make the existing backups disappear.
#
# Optional encryption (audit S27): if BACKUP_ENCRYPT_RECIPIENT holds one or
# more age public keys (age1…, separated by spaces), each dump is encrypted
# for them BEFORE it reaches the disk (tiai-….dump.age); the private key is
# never on the server. Empty: unencrypted dumps, as before.
#
# Log attachments (C11): after each successful dump, the files of the
# `attachments` volume (mounted read-only on /attachments) are copied into
# attachments/ next to the dumps — incremental: one file per SHA-256 hash,
# immutable, copied once and then only "touched" on each cycle (encrypted
# as <sha>.age like the dumps if BACKUP_ENCRYPT_RECIPIENT is set). A copy
# the volume no longer holds is no longer touched, and goes after
# BACKUP_KEEP_DAYS days: a 14-day-old dump still finds its photos. Empty
# volume: nothing is purged while the database references attachments (lost
# volume, or database restored before "Putting the attachments back") or
# cannot say; if it references none (the last one was deleted), normal
# purge — a deleted photo does not stay in the copy forever.
set -eu

: "${POSTGRES_USER:?}"
: "${POSTGRES_PASSWORD:?}"
: "${POSTGRES_DB:?}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
RECIPIENTS="${BACKUP_ENCRYPT_RECIPIENT:-}"
# The compose mount. A variable for the tests only
# (backend/tests/test_backup_script.py): the compose file does not set it.
DIR="${BACKUP_DIR:-/backups}"
# The attachments volume (compose: attachments:/attachments:ro), and its
# copy. A variable for the tests only, like BACKUP_DIR.
ATTACHMENTS="${BACKUP_ATTACHMENTS_DIR:-/attachments}"
COPY="$DIR/attachments"

export PGPASSWORD="$POSTGRES_PASSWORD"

# Readable by the owner only (audit S27): a dump holds the password hashes,
# the computers' token hashes, the whole fleet. The directory itself is
# closed (created by Docker, it starts as 755), and dumps already there are
# tightened on the way: written before this setting, or by hand with a
# `docker compose exec … pg_dump` that did not inherit this umask.
umask 077
# The chmod fails where the container's root does not own the directory on
# the host (Docker with userns-remap or rootless, NFS with root squash). Said
# in the log rather than kept quiet: DEPLOYMENT.en.md promises a 700
# directory, and it is then the `chmod 700 backups` run on the host that
# closes it. Nothing is said if the directory is already 700.
if ! chmod 700 "$DIR" 2>/dev/null \
  && [ "$(stat -c %a "$DIR" 2>/dev/null)" != 700 ]; then
  echo "WARNING: $DIR could not be closed (chmod 700 refused) — on the host: chmod 700 deploy/backups" >&2
fi
chmod 600 "$DIR"/tiai-*.dump "$DIR"/tiai-*.dump.age 2>/dev/null || true

# Encryption requested but impossible: stop, code 1, BEFORE any dump. Never
# a fallback to cleartext (the configuration says otherwise), and no purge:
# the existing backups stay. The container restarts in a loop
# ("Restarting" in `docker compose ps`) and repeats the reason in the log.
refuse() {
  echo "FAILED: $1 — no dump written, the existing backups are kept" >&2
  exit 1
}
AGE_ARGS=""
if [ -n "$RECIPIENTS" ]; then
  set -f # no pathname expansion on the value, before it is checked
  for r in $RECIPIENTS; do
    case "$r" in
      AGE-SECRET-KEY-*)
        refuse "BACKUP_ENCRYPT_RECIPIENT contains an age PRIVATE key — it has no business on the server: remove it from .env, put only the public key (age1…) there, and treat the private key as compromised" ;;
      age1*[!a-z0-9]* | age1) refuse "BACKUP_ENCRYPT_RECIPIENT: \"$r\" is not an age public key (age1…)" ;;
      age1*) AGE_ARGS="$AGE_ARGS -r $r" ;;
      *) refuse "BACKUP_ENCRYPT_RECIPIENT: \"$r\" is not an age public key (age1…)" ;;
    esac
  done
  set +f
  command -v age >/dev/null 2>&1 \
    || refuse "BACKUP_ENCRYPT_RECIPIENT is set but age cannot be found in the container — rebuild the image: docker compose build --pull db-backup && docker compose up -d --force-recreate db-backup"
  # A key with a wrong checksum passes the check above: it is age that
  # refuses it (its message follows in the log).
  # shellcheck disable=SC2086 # AGE_ARGS: age1[a-z0-9]* words, checked
  printf 'tiai' | age $AGE_ARGS >/dev/null \
    || refuse "BACKUP_ENCRYPT_RECIPIENT refused by age"
fi

# Writes the dump to the file $1: in cleartext, or encrypted on the fly —
# pg_dump writes into a pipe, age encrypts, no cleartext byte touches the
# disk. Succeeds only if pg_dump AND age succeeded.
#
# The exit code of a pipe is that of its last command (age), and `pipefail`
# is not POSIX: pg_dump's comes back through descriptor 3, read by the
# command substitution. The dump is only taken as good if that code was
# read AND is 0 — nothing read (subshell killed) counts as a failure. No
# marker file: the previous one recorded the failure in /tmp, and where it
# could not be written (read-only container, Docker's disk full — the very
# event that cuts the dump short), a truncated dump passed for a good one.
dump() {
  if [ -z "$AGE_ARGS" ]; then
    pg_dump -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$1"
    return
  fi
  age_status=0
  # shellcheck disable=SC2086
  pg_status="$(
    exec 3>&1
    {
      pg_dump -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc 3>&-
      echo "$?" >&3
    } | age $AGE_ARGS -o "$1" >/dev/null 3>&-
  )" || age_status=1
  [ "$pg_status" = 0 ] && [ "$age_status" = 0 ]
}

# The number of attachments the database references, on the output: fails
# (code 1) if it cannot say — unreachable within ten seconds, missing table,
# an answer that is not a number. psql is in the image (that of db).
attachment_rows() {
  rows="$(PGCONNECT_TIMEOUT=10 psql -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
    -X -A -t -q -v ON_ERROR_STOP=1 \
    -c 'SELECT count(*) FROM intervention_attachments' 2>/dev/null)" || return 1
  case "$rows" in '' | *[!0-9]*) return 1 ;; esac
  echo "$rows"
}

# Incremental copy of the attachments (C11). Returns 1 if a file could not
# be copied: the copy is then not purged (same rule as for the dumps).
# Missing volume (compose file from before C11): one line in the log, nothing
# else. Each file is written as <sha>.tmp (or <sha>.age.tmp) then renamed:
# an interrupted copy is never taken for a complete file.
copy_attachments() {
  if [ ! -d "$ATTACHMENTS" ]; then
    echo "attachments: $ATTACHMENTS missing (volume not mounted) — not copied"
    return 0
  fi
  if ! mkdir -p "$COPY"; then
    echo "FAILED: directory $COPY cannot be created — attachments not copied" >&2
    return 1
  fi
  chmod 700 "$COPY" 2>/dev/null || true
  chmod 600 "$COPY"/* 2>/dev/null || true
  failed=0
  copied=0
  kept=0
  seen=0
  for f in "$ATTACHMENTS"/*; do
    [ -f "$f" ] || continue
    sha="$(basename "$f")"
    case "$sha" in *[!0-9a-f]*) continue ;; esac
    [ "${#sha}" -eq 64 ] || continue
    seen=$((seen + 1))
    if [ -n "$AGE_ARGS" ]; then
      if [ -e "$COPY/$sha.age" ]; then
        touch "$COPY/$sha.age" || failed=1
        # A cleartext copy left over from before encryption: removed.
        rm -f "$COPY/$sha" || failed=1
        kept=$((kept + 1))
        continue
      fi
      # shellcheck disable=SC2086 # AGE_ARGS: age1[a-z0-9]* words, checked
      if age $AGE_ARGS -o "$COPY/$sha.age.tmp" "$f" \
        && mv "$COPY/$sha.age.tmp" "$COPY/$sha.age"; then
        chmod 600 "$COPY/$sha.age" 2>/dev/null || true
        # Switch to encryption: the cleartext copy goes once the encrypted
        # copy is written, not before.
        rm -f "$COPY/$sha" || failed=1
        copied=$((copied + 1))
      else
        rm -f "$COPY/$sha.age.tmp"
        failed=1
      fi
    else
      if [ -e "$COPY/$sha" ]; then
        touch "$COPY/$sha" || failed=1
        kept=$((kept + 1))
        continue
      fi
      if [ -e "$COPY/$sha.age" ]; then
        touch "$COPY/$sha.age" || failed=1
        kept=$((kept + 1))
        continue
      fi
      if cp "$f" "$COPY/$sha.tmp" && mv "$COPY/$sha.tmp" "$COPY/$sha"; then
        chmod 600 "$COPY/$sha" 2>/dev/null || true
        copied=$((copied + 1))
      else
        rm -f "$COPY/$sha.tmp"
        failed=1
      fi
    fi
  done
  if [ "$failed" != 0 ]; then
    echo "FAILED: attachment copy ($copied copied) — copy not purged" >&2
    return 1
  fi
  # Empty volume: the database says whether that is normal. It still
  # references attachments (lost volume, database restored before "Putting
  # the attachments back"): no purge, the copy is all that is left of the
  # files. It cannot answer (table not yet created by the migrations,
  # database unreachable): no purge either, the next cycle decides.
  # It references none (the last one was deleted): normal purge, otherwise
  # the copies of deleted photos — personal data, EXIF included — would stay
  # forever. On a rebuilt server, the off-site copy is therefore put next to
  # it, in a directory this script never purges (DEPLOYMENT.en.md): the new
  # database references none.
  if [ "$seen" -eq 0 ]; then
    if ! refs="$(attachment_rows)"; then
      echo "attachments: empty volume and database silent (missing table or unreachable) — copy not purged"
      return 0
    fi
    if [ "$refs" -gt 0 ]; then
      echo "attachments: empty volume, $refs referenced in the database — copy kept, not purged"
      return 0
    fi
  fi
  # What the volume no longer holds is no longer touched: gone after
  # KEEP_DAYS days. So are the .tmp files of an interrupted copy.
  find "$COPY" -maxdepth 1 -type f -mtime +"$KEEP_DAYS" -exec rm -- {} + \
    || echo "WARNING: incomplete purge of attachments older than $KEEP_DAYS days" >&2
  echo "attachments: $copied copied, $kept already present"
  return 0
}

if [ -n "$AGE_ARGS" ]; then
  ext=dump.age
  how=", encrypted"
else
  ext=dump
  how=""
fi

while :; do
  # A leftover .partial comes from an interrupted dump (container stopped
  # while writing): never a valid backup. Removed, rather than left readable
  # and never purged — but only after an hour without writes: more recent,
  # it may be the dump in progress of another instance sharing the
  # directory. `|| true`: a read-only directory must not stop the script
  # (set -e), and so restart the container in a loop.
  # `-exec rm`, not `-delete`: an option busybox find does not have in all
  # its builds (Ubuntu's, for example).
  find "$DIR" -maxdepth 1 -type f -name '.tiai-*.partial' -mmin +60 \
    -exec rm -- {} + 2>/dev/null || true

  stamp="$(date -u +%Y%m%d-%H%M%S)"
  tmp="$DIR/.tiai-${stamp}.${ext}.partial"
  out="$DIR/tiai-${stamp}.${ext}"
  # Custom format (-Fc): compressed, and pg_restore can extract a single
  # table from it if needed. Written as .partial first then renamed: an
  # interrupted dump can never be taken for a valid backup.
  if dump "$tmp"; then
    mv "$tmp" "$out"
    # A purge that fails (file cannot be deleted) is reported without
    # stopping the script: under set -e, the container would restart in a
    # loop, with one more dump on each cycle.
    # Only this script's dumps, by their exact name
    # (tiai-YYYYMMDD-HHMMSS.dump, or .dump.age when encrypted) and at the root
    # of the directory: a manual dump (tiai-avant-operation.dump, see
    # DEPLOYMENT.en.md) or one filed in a subdirectory is never purged. Both
    # forms, whatever today's setting: the cleartext dumps from before
    # encryption go when they expire. One `find` per form: no \( -o \).
    for daily in dump dump.age; do
      find "$DIR" -maxdepth 1 -type f \
        -name "tiai-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9].$daily" \
        -mtime +"$KEEP_DAYS" -exec rm -- {} + \
        || echo "WARNING: incomplete purge of dumps older than $KEEP_DAYS days" >&2
    done
    # After a successful dump only. A failure is reported in the log, without
    # stopping the script: the container would restart in a loop, with one
    # more dump on each cycle.
    copy_attachments || true
    # Last: the line that closes the cycle (the tests wait for it).
    echo "backup OK: $(basename "$out") ($(du -h "$out" | cut -f1)$how)"
  else
    rm -f "$tmp"
    echo "FAILED: backup $stamp — the existing dumps are kept" >&2
  fi
  sleep 86400
done
