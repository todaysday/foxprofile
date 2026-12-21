#!/bin/sh
# Run as root on the Master after updating FoxProfile or systemd-resolved.
set -eu
unit=foxprofile-extension.service
systemctl is-active --quiet "$unit"
pid=$(systemctl show -p MainPID --value "$unit")
test "$pid" -gt 1
nsenter --target "$pid" --mount -- sh -ec '
    findmnt -rn -M /run/systemd/resolve -t tmpfs -O ro
    findmnt -rn -M "$(readlink -f /etc/resolv.conf)" -O ro
    test /etc/resolv.conf -ef /opt/foxprofile-extension/resolv.conf
    test "$(stat -Lc %u:%a /etc/resolv.conf)" = 0:644
    getent ahosts "$1" >/dev/null
' sh "${1:-example.com}"
test "$pid" = "$(systemctl show -p MainPID --value "$unit")"
echo "FoxProfile resolver check passed (PID $pid)"
