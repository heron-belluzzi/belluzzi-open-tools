#!/usr/bin/env bash
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true ]]
export LC_ALL=C TZ=UTC
umask 022
version=v22.24.0
node_sha=d97f6cf3dcda8aac8401ffc168b0e6b6debb387a10816752e40e4bc88de33fa2
fonts=d50d12f162efc7bde4ce60f64b03949c56c9f317
work=$(mktemp -d "$RUNNER_TEMP/tools-package.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
archive=node-$version-linux-x64.tar.xz
curl --retry 3 -fsSL "https://nodejs.org/dist/$version/$archive" -o "$work/$archive"
echo "$node_sha  $work/$archive" | sha256sum -c -
tar -xJf "$work/$archive" -C "$work" --strip-components=1 \
  "node-$version-linux-x64/bin/node" "node-$version-linux-x64/LICENSE"
test "$("$work/bin/node" -v)" = "$version"
for font in fraunces inter jetbrainsmono; do
  curl --retry 3 -fsSL "https://raw.githubusercontent.com/google/fonts/$fonts/ofl/$font/OFL.txt" -o "$work/$font-OFL.txt"
done

assemble() {
  local stage="$work/$1"
  mkdir -p "$stage/bin" "$stage/build" "$stage/licenses/fonts"
  install -m755 "$work/bin/node" "$stage/bin/node"
  install -m755 edge/target/release/tools-edge "$stage/tools-edge"
  cp LICENSE edge/tools.service "$stage/"
  cp "$work/LICENSE" "$stage/licenses/node-LICENSE"
  cp "$work/"*-OFL.txt "$stage/licenses/fonts/"
  cp -R edge/target/release/rust-licenses "$stage/licenses/rust"
  cp -R out "$stage/"
  cp -R build/edge build/src "$stage/build/"
  python3 edge/licenses.py npm "$stage/licenses/npm"
  printf 'commit %s\nnode %s\narchive-sha256 %s\n' "$GITHUB_SHA" "$version" "$node_sha" > "$stage/RELEASE"
  (
    cd "$stage"
    test -z "$(find . -type l -print -quit)"
    test ! -e mock.cjs
    find . -type f -print0 | sort -z | xargs -0 sha256sum > ../manifest
    mv ../manifest SHA256SUMS
    tar --format=gnu --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner \
      --mode='u=rwX,go=rX' -cf - . | gzip -n -6 > "$work/$1.tar.gz"
  )
}
assemble first
assemble second
cmp "$work/first.tar.gz" "$work/second.tar.gz"
mv "$work/first.tar.gz" tools-linux-x64.tar.gz
sha256sum tools-linux-x64.tar.gz | tee tools-linux-x64.tar.gz.sha256
