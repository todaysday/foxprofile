#!/bin/sh
# Run in a disposable Ubuntu 24.04 build environment with deb-src enabled.
set -eu
patch_file=$(realpath "$(dirname "$0")/x11vnc-utf8.patch")
out=$(realpath "$1")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
apt-get source x11vnc=0.9.16-10
sha256sum -c <<'SUMS'
ce203e7d4cfaba859502b958824511f328f6f142945277251d3c452406374377  x11vnc_0.9.16.orig.tar.gz
602731fcb3873ed5133b037b15b1debfd8ce1a4182795759ca5e1bee20b9d485  x11vnc_0.9.16-10.debian.tar.xz
SUMS
cd x11vnc-0.9.16
patch --batch --fuzz=0 -p1 < "$patch_file"
autoreconf -fi
./configure
make -j4
install -m 0755 src/x11vnc "$out"
sha256sum "$out"
