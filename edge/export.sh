#!/usr/bin/env bash
# Run only in a disposable CI checkout after the normal Next build.
set -eu
test "${GITHUB_ACTIONS:-}" = true
npx --no-install tsc edge/analyze.ts --outDir build --target es2022 --module commonjs --esModuleInterop --skipLibCheck
mkdir build/routes
trap 'mv build/routes/site-check src/app/api/; mv build/routes/proxy.ts src/' EXIT
mv src/proxy.ts src/app/api/site-check build/routes/
TOOLS_EXPORT=1 npx --no-install next build
for lang in pt en; do
  test -s out/$lang.html
  test -s out/$lang/opengraph-image
  for tool in qr pass data utm check; do test -s out/$lang/$tool.html; done
done
