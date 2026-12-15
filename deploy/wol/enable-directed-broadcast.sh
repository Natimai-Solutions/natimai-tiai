#!/bin/sh
# Allows the (Linux) Docker host to relay to the LAN the Wake-on-LAN magic
# packet sent by the `backend` container — see DEPLOYMENT.en.md,
# "Waking computers (Wake-on-LAN)", step 3.
#
# Why: the backend runs on a Docker bridge (br-xxxx). Its datagram,
# addressed to the broadcast address of the computer's subnet (192.168.1.255 for example),
# reaches the host through this bridge — and Linux does not forward a directed broadcast
# from one interface to another by default (RFC 2644). The kernel only relays it
# if `bc_forwarding` is 1 both on `all` AND on the interface THROUGH
# WHICH THE PACKET ENTERS, i.e. the Docker bridge — not the LAN interface,
# which is only the exit. A setting applied to the LAN card alone does nothing.
#
# This script:
#   1. persists `all` and `default` in /etc/sysctl.d/ (survives a reboot;
#      `default` makes the bridges Docker creates later inherit the setting,
#      including when `docker compose down/up` recreates the network);
#   2. applies it to the Docker bridges that already exist, created before this `default`.
#
# Usage: sudo sh deploy/wol/enable-directed-broadcast.sh
# Idempotent — safe to run again.
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "This script changes sysctl settings: run it with sudo." >&2
    exit 1
fi
if [ ! -d /proc/sys/net/ipv4/conf ]; then
    echo "No Linux IPv4 stack here: this setting only applies to a Linux Docker host" >&2
    echo "(on Docker Desktop for Windows/macOS, see DEPLOYMENT.en.md — relaying is not possible)." >&2
    exit 1
fi

CONF=/etc/sysctl.d/99-tiai-wol.conf
cat > "$CONF" <<'SYSCTL'
# Tia'i — relay of directed broadcasts (Wake-on-LAN sent from the backend
# container to the LAN). The kernel requires `all` AND the inbound interface (the
# Docker bridge); `default` covers the bridges created after this setting.
net.ipv4.conf.all.bc_forwarding = 1
net.ipv4.conf.default.bc_forwarding = 1
SYSCTL
sysctl -q -p "$CONF"

# The bridges already present inherited the old `default` (0) when they were created.
applied=""
for f in /proc/sys/net/ipv4/conf/docker0/bc_forwarding \
         /proc/sys/net/ipv4/conf/br-*/bc_forwarding; do
    [ -e "$f" ] || continue
    echo 1 > "$f"
    applied="$applied $(basename "$(dirname "$f")")"
done

echo "bc_forwarding = 1 on all, default${applied:+ and on the Docker bridges:$applied}."
echo "Persisted in $CONF."
echo
echo "Check: sudo tcpdump -ni <LAN interface> udp port 9, while clicking 'Wake the computer'."
