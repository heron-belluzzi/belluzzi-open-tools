# Static distribution and Rust API

This is an opt-in deployment. The existing Next standalone build remains the fallback.
No workflow here installs a service, changes a proxy, or promotes a release.

The Rust listener serves the Next static export, negotiates language, handles aliases,
owns POST validation, admission, concurrency, deadlines and status mapping. It starts a
fresh Node 22 process for each admitted URL. The only data exchanged is JSON on pipes.
The original TypeScript analyzer still owns DNS validation and pinning, TLS inspection,
redirect checks, byte budgets, parsing and scoring. There is no resident JS runtime.
This saves idle RAM at the expense of cold CPU and transient memory for up to two
simultaneous analyses. Do not size the host from idle PSS alone.

## Build and verify

Use the CI checkout on Linux with Node 22 and Rust stable. The locked release build
and tests run before the baseline and static Playwright suites. The export script
temporarily excludes the dynamic Next endpoint and proxy only on disposable runners,
restoring them on exit. Do not set GITHUB_ACTIONS on a developer checkout.
The release needs only the following root-owned, read-only files:

- tools-edge from edge/target/release, executable
- out/ including the hidden and framework asset paths
- build/edge/analyze.js and build/src/lib/site-check/ from the TypeScript compilation
- node_modules/ from npm ci --omit=dev for the same package-lock.json and architecture

Never ship the mock preload, test files, environment files or a developer checkout.
Build against a compatible glibc and verify ldd, Node 22 on the system PATH, trust
store, DNS and read permissions before activation. DynamicUser needs execute permission
on parent directories. The service has no dependencies on application credentials.

The isolated comparison runs edge/measure.py next before export and edge/measure.py
edge afterwards on the same runner. Both inherit the synthetic preload. A single warm
pass visits all twelve localized pages, then 240 sequential HTML GETs and four sequential
mocked HTTP POSTs. A separate mock checks TLS report parity and two slow concurrent
checks exercise the BUSY response while measuring the concurrent peak. Linux process-tree PSS is sampled after warmup and every 10 ms during
the POSTs. CPU seconds come from /proc stat including waited-for children, excluding
the client, browser, PM2 and reverse proxy. Short peaks may be missed and CPU resolution
is one clock tick. Compare trends over multiple runs before making capacity guarantees.
The report comparison excludes timestamps and elapsed durations. No real target is needed.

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
