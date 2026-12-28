# Static distribution and Rust API

This is an opt-in deployment. The existing Next standalone build remains the fallback.
Only the disposable GitHub-hosted runner starts a test service and local proxy.
The workflow has no production access or promotion step.

The Rust listener serves the Next static export, negotiates language, handles aliases,
owns POST validation, admission, concurrency, deadlines and status mapping. Two exclusive
Node 22 processes parse an in-memory document before the listener binds. This
uses an injected offline request function, never a public URL or a user report.
One ready process alone would leave the second simultaneous request cold.
Sequential checks prefer the first slot. After 20 jobs or any error the owner
kills and waits for its child, then refills that slot in the background.
The other ready slot takes new work. When both are busy with replacement,
requests can wait for readiness within the same 18-second analysis budget.
A failed refill exits the service for systemd recovery. No idle timer replaces
healthy resident processes. This trades higher idle PSS and potentially longer
retention of unreachable heap data for predictable latency after quiet periods.
Set TOOLS_ONE_SHOT=1 for process isolation per check. TOOLS_LAZY=1 retains
the previous six-second idle eviction and document hint. One-shot takes
precedence. Both overrides require a service restart.
The export verifies that Cheerio's parser entry exports the identical load
function before bypassing unused streaming and HTTP imports in the child.
Requests and responses use one JSON line per message on private pipes. URLs never
appear on the command line. One request owns a pipe until completion, even after
client disconnect. An invalid frame, error report, or 18-second deadline retires the
process before releasing its slot. systemd stops the entire control group.
The original TypeScript analyzer still owns DNS validation and pinning, TLS inspection,
redirect checks, byte budgets, parsing and scoring. The analyzer has no cross-request
report cache, cookie jar or mutable per-user globals. Each outbound request has its
own agent with fresh DNS checks and pinned address, including redirects. V8 can
retain unreachable heap data until collection or exit. This is logical isolation,
not a separate OS process per customer. Use one-shot mode if that boundary is needed.
Sparse requests still pay cold startup cost. Size memory for two active children.

The parent accepts at most 4 MiB per newline-delimited frame and checks the
per-worker sequence, report structure and summary counts before sending a 200.
Unexpected frames retire the worker and produce a generic 502. Client disconnects
do not release the pipe early. Admission maintains an ordered deadline index for up
to 10,000 normalized client addresses. Each POST clears at most 16 expired entries
plus the caller's own expired window. Unknown clients at capacity receive 429.
The loopback boundary suite measures health p95 under 4,000 rejected requests with
a full table. Its 150 ms ceiling is a CI regression check, not a production SLA.

## Build and verify

Use the CI checkout on Linux with Node 22.24.0 and Rust stable. The locked release build
and tests run before the baseline and static Playwright suites. The export script
temporarily excludes the dynamic Next endpoint and proxy only on disposable runners,
restoring them on exit. Do not set GITHUB_ACTIONS on a developer checkout.
Download the matching tools-linux-x64-COMMIT artifact from a successful CI run.
The archive contains the executable, static site, service unit, analysis code,
locked transitive dependencies of cheerio and ipaddr.js, and the official x64
Linux Node binary. No package install, NVM initialization or home access is needed.
The packager verifies the Node tarball against the SHA-256 pinned in edge/package.sh
and checks the extracted version. For upgrades check the new digest against the
signed release checksums and update the setup-node version and test together.

Check the commit and archive digest against the trusted CI log before unpacking.
With an empty staging directory, run:

```sh
sha256sum -c tools-linux-x64.tar.gz.sha256
tar --no-same-owner -xzf tools-linux-x64.tar.gz -C "$stage"
(cd "$stage" && sha256sum --quiet -c SHA256SUMS && ./bin/node -v && cat RELEASE)
```

Retain LICENSE and licenses/ with the distribution. They include the Node release
license and notices, font OFLs, Rust and npm inventories and upstream license files.
The font notices in edge/font-licenses come from google/fonts at revision
d50d12f162efc7bde4ce60f64b03949c56c9f317 under ofl/{fraunces,inter,jetbrainsmono}.
Archive metadata, ordering, ownership, permissions and gzip timestamps are normalized.
CI assembles twice in separate directories and requires byte equality before testing
the extracted tarball. This verifies reproducible packaging from the same compiled
inputs. Independent rebuilds with different toolchains or upstream fonts may differ.
The checksum files check integrity, not the identity of the publisher.

Never ship the mock preload, test files, environment files or a developer checkout.
Build against a compatible glibc and verify ldd, bin/node --version, trust
store, DNS and read permissions before activation. DynamicUser needs execute permission
on parent directories. The service has no dependencies on application credentials.

The target has glibc 2.36, systemd 252 and Nginx 1.30.9. Its existing Node lives
under a home directory hidden by ProtectHome. Keep that restriction. CI checks the
Rust executable's required glibc symbols against 2.36. The integration runner checks
the unit, the candidate and previous listeners, headers, blocked target and both
directions of an Nginx switch on loopback. It runs Playwright through Nginx against
the extracted archive, with ProtectHome and PATH restricted to the bundled bin/.
It does not model public TLS or Cloudflare. The data-studio accessibility check
runs 12 additional times against each direct listener without retries. Keep text
and background changes atomic on selected tabs, as crossfading the two can produce
an intermediate unreadable state even when the final colors pass.

The isolated comparison runs edge/measure.py next before export and then single,
resident and legacy edge on the same runner. All inherit the synthetic preload. A single warm
pass visits all twelve localized pages, then 240 sequential HTML GETs and four sequential
mocked HTTP POSTs including the first API call, followed by ten distinct URLs.
A separate mock checks TLS report parity and two slow concurrent
checks exercise the BUSY response while measuring the concurrent peak. Linux process-tree PSS is sampled after warmup and every 10 ms during
the POSTs. Seven seconds after the concurrent pair, CI requires two resident workers and zero lazy or one-shot workers.
CPU seconds come from /proc stat including live and waited-for children, excluding
the client, browser, PM2 and reverse proxy. Short peaks may be missed and CPU resolution
is one clock tick. Compare trends over multiple runs before making capacity guarantees.
The report comparison excludes timestamps and elapsed durations. No real target is needed.

CI repeats mixed traffic twice per server, including 4.9, 5, 5.1 and 6.3
second pauses, the 21st job and eleven overlapping pairs. Each batch includes
12 page requests during the pause. Only navigation-5 adds document headers
and 250 ms after the first page set. Direct series include any cold starts.
Two additional 60-second quiet periods on Next and resident check PID stability,
idle CPU and PSS, followed directly by 21 POSTs without page requests. Boot
costs are logged separately. Use first_ms for the return from idle and last_ms
for the 21st response. Replacements count toward CPU and PSS.
The nearest-rank p95 of five is the maximum. Compare raw latencies too.
An unexpected status or mismatched target fails the run. Tree averages
integrate 25 ms samples through seven seconds of final idle time.
Review both cold and navigation results before considering a switch.
The Debian 12 x86-64 archive includes this guide, RELEASE and SHA256SUMS.
CI runs the unpacked package in Debian 12 userspace on a shared Linux kernel
with networking disabled except loopback, checking hashes, startup, both
locales and a blocked target. The separate Ubuntu host exercises systemd,
Nginx, Playwright and rollback. This does not validate a specific live host.

### Historical reference run (five-second policy)

[Run 52176439534](https://github.com/heron-belluzzi/belluzzi-open-tools/actions/runs/52176439534)
compared the following modes in order on one disposable runner. The first analysis
was cold, following HTML warmup. The later concurrent pair could reuse one worker.

| Metric | Next | One-shot | Five-second reuse |
| --- | ---: | ---: | ---: |
| Cold request, ms | 72.6 | 204.1 | 192.9 |
| Four checks including cold, CPU s | 0.10 | 1.04 | 0.24 |
| Ten subsequent checks, CPU s | 0.06 | 2.53 | 0.03 |
| Two overlapping checks, CPU s | 0.01 | 0.53 | 0.23 |
| Two overlapping checks, peak PSS MiB | 134.13 | 102.60 | 105.50 |
| PSS after six idle seconds, MiB | 134.16 | 2.10 | 2.12 |

Reuse wins over starting a fresh process for each burst while keeping a similar
idle footprint. Sustained low-frequency isolated calls can still cost more CPU
than a resident Next runtime. Do not extrapolate these fixture timings to real
network latency. The single-run differences near one clock tick are noisy.
CI also injects a disposable mock into the test unit to verify that stopping the
service reaps a warm child. Never install this override on a live machine.

## Activation only after separate authorization

1. Keep the current PM2 instance on 3020, its service and the prior Nginx configuration
   available. Confirm free capacity for overlap and verify the candidate port 3021 is unused.
   Place the verified release in /opt/belluzzi-tools/releases/<sha> and point
   /opt/belluzzi-tools/current to it. Install edge/tools.service as tools.service under
   /etc/systemd/system. Check with systemd-analyze verify before daemon-reload and start.
2. Check the loopback health JSON and both locales, assets, robots, sitemap, OG image,
   alias query redirects, language cookie and CSP. Health alone does not exercise the
   analyzer. A synthetic POST containing http://127.0.0.1 must return 403 TARGET_BLOCKED
   before DNS or a connection. Do not enable the CI preload in production.
3. On the existing TLS virtual hosts keep certificate, trusted proxy and logging policy.
   Change only the upstream to 127.0.0.1:3021. Forward the original validated Host, overwrite X-Real-IP with $remote_addr after
   trusted real-IP normalization, and discard client-supplied forwarding headers.
   Never trust arbitrary CF headers. Disable proxy caching for API and language redirects.
   Keep upstream timeouts above 23 seconds, set a finite client body timeout and
   ensure the proxy accepts at least 4097 bytes so the API controls validation.
   Only one Rust instance may serve requests because limits are in memory.
4. Validate nginx -t before reload. Compare status codes, p95 latency, CPU and total
   service memory including child processes against the baseline. Keep both instances
   during the observation window. Enable boot persistence and retire only this site's
   dedicated PM2 instance after explicit approval. Avoid duplicate startup on reboot.

## Rollback

On unexpected 5xx, semantic drift, high CPU or memory pressure, verify the prior
standalone instance on 3020 first, starting its original PM2 service if necessary.
Restore the original proxy upstream and headers, validate nginx -t, reload and verify
the same checks through the old route. Drain and stop tools.service only after traffic
has switched back. Restore the previous boot policy. There is no database migration.
In-memory rate windows reset on process replacement. Do not restart shared services.
