#!/usr/bin/env bash
# Run only in a disposable CI checkout after the normal Next build.
set -eu
test "${GITHUB_ACTIONS:-}" = true
npx --no-install tsc edge/analyze.ts --outDir build --target es2022 --module commonjs --esModuleInterop --skipLibCheck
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
