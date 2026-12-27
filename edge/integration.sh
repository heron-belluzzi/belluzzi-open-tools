#!/usr/bin/env bash
# Only a fresh GitHub-hosted Linux runner. Never run on a deployment host.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
release=/opt/belluzzi-tools/current
unit=/run/systemd/system/tools.service
test ! -e /opt/belluzzi-tools
test ! -e "$unit"
if systemctl cat tools.service >/dev/null 2>&1; then exit 1; fi
work=$(mktemp -d "$RUNNER_TEMP/tools.XXXXXXXX")
cleanup() {
  set +e
  if [[ -n ${proxy:-} ]]; then kill -QUIT "$proxy"; wait "$proxy"; fi
  if [[ -n ${previous:-} ]]; then kill "$previous"; wait "$previous"; fi
  if [[ -n ${installed:-} ]]; then
    sudo systemctl stop tools.service
    sudo rm -f "$unit"
    sudo systemctl daemon-reload
  fi
  if [[ -n ${created:-} ]]; then sudo rm -rf /opt/belluzzi-tools; fi
  rm -rf -- "$work"
  test ! -e "$unit" && test ! -e /opt/belluzzi-tools && test ! -e "$work" || exit 1
}
trap cleanup EXIT
sudo mkdir /opt/belluzzi-tools
created=1
sudo mkdir -p "$release/bin" "$release/build"
sudo install -m755 "$(command -v node)" "$release/bin/node"
sudo install -m755 edge/target/release/tools-edge "$release/tools-edge"
sudo cp -r out node_modules "$release/"
sudo cp -r build/edge build/src "$release/build/"
sudo chmod -R a+rX "$release"
# A CI-only preload keeps a successful child warm for the shutdown test.
sudo install -m644 edge/mock.cjs "$release/mock.cjs"
sed '/^\[Service\]/a Environment=NODE_OPTIONS=--require=/opt/belluzzi-tools/current/mock.cjs' edge/tools.service |
  sudo tee "$unit" >/dev/null
installed=1
sudo systemctl daemon-reload
sudo systemd-analyze verify "$unit"
sudo systemctl start tools.service
curl --retry 5 --retry-connrefused -fsS http://127.0.0.1:3021/api/health
HOSTNAME=127.0.0.1 PORT=3020 node "$RUNNER_TEMP/previous/server.js" &
previous=$!
curl --retry 5 --retry-connrefused -fsS http://127.0.0.1:3020/api/health
if [[ -x /usr/sbin/nginx ]]; then
  nginx=/usr/sbin/nginx
else
  (cd "$work" && apt-get download nginx && dpkg-deb -x nginx*.deb pkg)
  nginx="$work/pkg/usr/sbin/nginx"
fi
configure() {
  cat > "$work/nginx.conf" <<CONFIG
daemon off;
pid $work/nginx.pid;
error_log stderr warn;
events {}
http {
  access_log off;
  client_body_temp_path $work/body;
  proxy_temp_path $work/proxy;
  fastcgi_temp_path $work/fastcgi;
  uwsgi_temp_path $work/uwsgi;
  scgi_temp_path $work/scgi;
  server {
    listen 127.0.0.1:13020;
    location / {
      proxy_set_header Host \$host;
      proxy_set_header X-Real-IP \$remote_addr;
      proxy_pass http://127.0.0.1:$1;
      add_header X-Test-Upstream \$upstream_addr always;
    }
  }
}
CONFIG
  "$nginx" -e stderr -p "$work/" -c nginx.conf -t
}
check() {
  local base=http://127.0.0.1:13020
  curl -fsS -D "$work/headers" "$base/pt/qr" -o "$work/page"
  grep -qi "x-test-upstream: 127.0.0.1:$1" "$work/headers"
  grep -qi 'content-security-policy:' "$work/headers"
  grep -q '<html' "$work/page"
  curl -sS -D "$work/headers" -H 'Host: qr.belluzzi.dev' -H 'Accept-Language: en' "$base/?x=1" -o /dev/null
  grep -qi 'location: https://tools.belluzzi.dev/en/qr?x=1' "$work/headers"
  test "$(curl -sS -o "$work/result" -w '%{http_code}' -H 'Content-Type: application/json' -d '{"url":"http://127.0.0.1"}' "$base/api/site-check")" = 403
  grep -q TARGET_BLOCKED "$work/result"
  echo "verified upstream $1"
}
configure 3020
"$nginx" -e stderr -p "$work/" -c nginx.conf &
proxy=$!
sleep 1
check 3020
configure 3021
kill -HUP "$proxy"
sleep 1
check 3021
curl -fsS -H 'Content-Type: application/json' -d '{"url":"http://fixture.invalid/"}' \
  http://127.0.0.1:13020/api/site-check -o "$work/report"
grep -q normalizedUrl "$work/report"
parent=$(systemctl show tools.service -p MainPID --value)
child=$(pgrep -P "$parent" -x node)
configure 3020
kill -HUP "$proxy"
sleep 1
test -d "/proc/$child"
sudo systemctl stop tools.service
test ! -d "/proc/$child"
echo 'systemd reaped the warm analyzer'
check 3020
