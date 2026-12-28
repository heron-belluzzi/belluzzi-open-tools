#!/usr/bin/env bash
# Run only in a disposable CI checkout after the normal Next build.
set -eu
test "${GITHUB_ACTIONS:-}" = true
npx --no-install tsc edge/analyze.ts --outDir build --target es2022 --module commonjs --esModuleInterop --skipLibCheck
# Keep the exact parse5-backed load function, skip Cheerio's unused HTTP client.
node <<'JS'
const fs = require('node:fs');
const path = require('node:path');
const parser = path.join(path.dirname(require.resolve('cheerio')), 'load-parse.js');
require('node:assert/strict').equal(require(parser).load, require('cheerio').load);
for (const name of ['analyzer', 'agent-analyzer']) {
  const file = 'build/src/lib/site-check/' + name + '.js';
  const source = fs.readFileSync(file, 'utf8');
  const updated = source.replace('require("cheerio")',
    'require(require("node:path").join(require("node:path").dirname(require.resolve("cheerio")), "load-parse.js"))');
  if (updated === source) throw Error('Check parser imports in ' + name);
  fs.writeFileSync(file, updated);
}
JS
proxy=src/proxy.ts
api=src/app/api/site-check/route.ts
test ! -e "$proxy.disabled" && test ! -e "$api.disabled" || exit 1
restore() {
  if test -f "$api.disabled"; then mv "$api.disabled" "$api"; fi
  if test -f "$proxy.disabled"; then mv "$proxy.disabled" "$proxy"; fi
}
trap restore EXIT
mv "$proxy" "$proxy.disabled"
mv "$api" "$api.disabled"
set -x
TOOLS_EXPORT=1 npx --no-install next build
python3 edge/client_sources.py
for lang in pt en; do
  test -s out/$lang.html
  test -s out/$lang/opengraph-image
  for tool in qr pass data utm check; do test -s out/$lang/$tool.html; done
done
