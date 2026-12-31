#!/bin/sh
# Click-test of the page in a real browser, with pretend apps (about a minute). The real apps are never touched.
# Needs the images meetbox-dev (Python with websockets) and zenika/alpine-chrome:124. Pictures and results: the folder it names at the end.
cd "$(dirname "$0")/.." || exit 1
O=$(mktemp -d /tmp/deck-ui.XXXXXX) || exit 1; end() { docker rm -f deck-ui deck-uic >/dev/null 2>&1; }; trap end EXIT; trap 'exit 1' INT TERM; end
docker run -d --name deck-uic --pull=never --network host --shm-size=512m zenika/alpine-chrome:124 --no-sandbox --headless=new --remote-debugging-address=127.0.0.1 --remote-debugging-port=9344 about:blank >/dev/null
docker run --rm --name deck-ui --pull=never --network host --user "$(id -u):$(id -g)" --tmpfs /tmp:mode=1777,exec -e HOME=/tmp -v "$PWD:/deck:ro" -v "$O:/out" -w /tmp meetbox-dev python /deck/tests/ui.py; r=$?; echo "$O"; exit $r
