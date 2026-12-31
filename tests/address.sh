#!/bin/bash
# The fixed address (scripts/address) with a real NetworkManager in a pretend network of its own: the network of this box is not touched. 30 s, the first time a minute more.
cd "$(dirname "$(readlink -f "$0")")/.." || exit 1
if [ "$1" != inside ]; then
  T=$(mktemp -d); end() { docker rm -f dktest-other dktest-88 dktest-box; docker network rm dktest; rm -r "$T"; }; trap 'end >/dev/null 2>&1' EXIT
  printf 'FROM ubuntu:22.04\nRUN apt-get update -q && apt-get install -y -q --no-install-recommends network-manager iproute2 iputils-ping python3 dbus procps\n' | docker build -q -t dktest-net - >/dev/null && docker network create --subnet 192.168.77.0/24 --gateway 192.168.77.1 dktest >/dev/null || exit 1
  docker run -d --name dktest-other --network dktest --ip 192.168.77.3 alpine:latest sleep 100 >/dev/null
  (for _ in $(seq 200); do [ -e "$T/want" ] && break; sleep .25; done; docker run -d --name dktest-88 --network dktest --ip 192.168.77.88 alpine:latest sleep 60 >/dev/null; touch "$T/up") &
  timeout 100 docker run --rm --name dktest-box --network dktest --ip 192.168.77.2 --cap-add NET_ADMIN --cap-add SYS_ADMIN -v "$PWD:/deck:ro" -v "$T:/share" --entrypoint bash dktest-net /deck/tests/address.sh inside; r=$?; wait; exit $r
fi
export DECK_ETC=/tmp; bad=0; A="python3 -B /deck/scripts/address"
is() { s="$(ip -4 -br a show eth0 | awk '{print $3}') $(nmcli -g NAME con show --active | grep -v '^lo$')"; t=PASS; [ "$s" = "$2" ] || { t=FAIL; bad=1; }; echo "$t  $1  ($s)"; }
mkdir -p /run/dbus; dbus-daemon --system --fork; rm -f /usr/lib/NetworkManager/conf.d/10-globally*
printf '[main]\nplugins=keyfile\nno-auto-default=*\n[device]\nmatch-device=*\nmanaged=1\n' > /etc/NetworkManager/conf.d/a.conf; NetworkManager >/dev/null 2>&1; sleep 3
nmcli con add type ethernet ifname eth0 con-name Office ipv4.method manual ipv4.addresses 192.168.77.2/24 ipv4.gateway 192.168.77.1 ipv4.dns 192.168.77.1 ipv6.method disabled >/dev/null; nmcli --wait 20 con up Office >/dev/null
echo no | $A >/dev/null; is "no: nothing changes" "192.168.77.2/24 Office"
printf '1.2.3.4\n192.168.77.1\n192.168.77.255\nhello\n192.168.77.3\n' | $A >/dev/null; is "wrong and used addresses are refused" "192.168.77.2/24 Office"
printf '\n' | $A >/dev/null; is "Enter takes .88" "192.168.77.88/24 deck-fixed"
$A back >/dev/null; is "back: as before" "192.168.77.2/24 Office"
touch /share/want; for _ in $(seq 60); do [ -e /share/up ] && break; sleep .25; done
printf '\n' | $A >/dev/null; is ".88 is taken: not suggested" "192.168.77.2/24 Office"
python3 -B - <<'P' >/dev/null
import importlib.machinery as m, importlib.util as u, ipaddress
l = m.SourceFileLoader("a", "/deck/scripts/address"); a = u.module_from_spec(u.spec_from_loader("a", l)); l.exec_module(a); a.reach = lambda n: False; a.put(ipaddress.ip_address("192.168.77.91"), a.now())
P
is "the router does not answer: the old address returns" "192.168.77.2/24 Office"
echo 192.168.77.92 | $A >/dev/null; pkill NetworkManager; sleep 1; ip addr flush dev eth0; NetworkManager >/dev/null 2>&1; sleep 6; is "after a restart the fixed one is there" "192.168.77.92/24 deck-fixed"
exit $bad
