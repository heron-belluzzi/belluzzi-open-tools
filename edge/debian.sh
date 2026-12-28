#!/usr/bin/env bash
# Executed inside an unprivileged, networkless Bookworm container on Actions.
set -euo pipefail
. /etc/os-release
test "$ID" = debian
test "$VERSION_ID" = 12
echo "$PRETTY_NAME $(getconf GNU_LIBC_VERSION)"
mkdir /tmp/release
cd /tmp/release
tar -xzf /input.tar.gz --no-same-owner
sha256sum --quiet -c SHA256SUMS
test "$(bin/node -v)" = v22.24.0
export PATH=/tmp/release/bin:$PATH
./tools-edge &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" || true' EXIT
node <<'JS'
const assert = require('node:assert/strict');
const base = 'http://127.0.0.1:3000';
(async () => {
  let health;
  for (let i=0; i<50; i++) {
    health = await fetch(base+'/api/health').catch(() => null);
    if (health) break;
    await new Promise(resolve => setTimeout(resolve,100));
  }
  assert.equal((await health.json()).status,'ok');
  for (const lang of ['en','pt']) {
    const page = await fetch(base+'/'+lang+'/check');
    assert.equal(page.status,200);
    assert.match(await page.text(), /<html/);
  }
  const denied = await fetch(base+'/api/site-check',{
    method:'POST',headers:{'content-type':'application/json'},
    body:JSON.stringify({url:'http://127.0.0.1'})
  });
  assert.equal(denied.status,403);
  assert.equal((await denied.json()).error.code,'TARGET_BLOCKED');
  console.log('Debian 12 archive smoke passed');
})();
JS
