"""Run only against the isolated candidate on loopback with synthetic child processes."""
import concurrent.futures
import contextlib
import http.client
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time

BINARY = Path("edge/target/release/tools-edge").resolve()
PRELOAD = Path("edge/mock.cjs").resolve()
API = "/api/site-check"


def client():
    return http.client.HTTPConnection("127.0.0.1", 3042, timeout=6)


def post(conn, body, expected, ip="192.0.2.1", mime="application/json"):
    conn.request("POST", API, body, {"Content-Type": mime, "X-Real-IP": ip})
    response = conn.getresponse()
    data = json.loads(response.read())
    assert response.status == expected, (response.status, expected)
    assert response.getheader("Cache-Control") == "no-store"
    return data


def health(conn):
    conn.request("GET", "/api/health")
    res = conn.getresponse()
    assert res.status == 200 and json.loads(res.read())["status"] == "ok"


def children(proc):
    return {child for f in Path(f"/proc/{proc.pid}/task").glob("*/children")
            for child in f.read_text().split()}


@contextlib.contextmanager
def service(cwd=None, resident=False):
    env = dict(os.environ, TOOLS_PORT="3042", NODE_OPTIONS="" if cwd else f"--require={PRELOAD}")
    if not resident: env["TOOLS_LAZY"] = "1"
    proc = subprocess.Popen([BINARY], cwd=cwd, env=env, start_new_session=True)
    try:
        for _ in range(50):
            assert proc.poll() is None
            try:
                with contextlib.closing(client()) as c:
                    health(c)
                break
            except ConnectionRefusedError:
                time.sleep(.05)
        else:
            raise RuntimeError("candidate not ready")
        yield proc
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=5)


def body(path):
    return json.dumps({"url": "http://fixture.invalid/" + path}).encode()


with tempfile.TemporaryDirectory() as directory:
    fake = Path(directory) / "build/edge/analyze.js"
    fake.parent.mkdir(parents=True)
    fake.write_text("""
if (process.argv[2] === "--prepare") process.stdout.write("ready\\n");
const lines = require("node:readline").createInterface({input:process.stdin});
lines.on("line", line => {
    const {id,url} = JSON.parse(line);
    if (url.endsWith("/empty")) process.stdout.write(JSON.stringify({id,result:{}})+"\\n");
    else if (url.endsWith("/wrong")) process.stdout.write(JSON.stringify({id:id+1,result:{error:{code:"INVALID_URL"}}})+"\\n");
    else process.stdout.write("x".repeat(4*1024*1024+1)); // No newline. The parent must stop reading.
});
""")
    with service(directory) as proc, contextlib.closing(client()) as conn:
        for case in ("empty", "large", "wrong"):
            assert post(conn, body(case), 502) == {"error":{"code":"TARGET_UNREACHABLE"}}
            assert not children(proc)
            health(conn)
    with service(directory, resident=True) as proc, contextlib.closing(client()) as conn:
        for case in ("empty", "large", "wrong"):
            before = children(proc)
            assert len(before) == 2
            assert post(conn, body(case), 502) == {"error":{"code":"TARGET_UNREACHABLE"}}
            assert len(before & children(proc)) == 1
            time.sleep(.5)
            health(conn)
    print("invalid, oversized and mismatched child frames rejected and reaped")

with service() as proc, contextlib.closing(client()) as conn:
    for payload in (b"{}", b"not JSON", b'{"url":42}', iter([b" " * 4095, b"{}"])):
        # A size rejection may close an incompletely drained chunked connection.
        with contextlib.closing(client()) as invalid:
            assert post(invalid, payload, 400)["error"]["code"] == "INVALID_URL"
    with contextlib.closing(client()) as invalid:
        post(invalid, body("bad"), 400, mime="application/jsonp")
    assert not children(proc)
    abandoned = client()
    abandoned.request("POST", API, body("slow"), {"Content-Type":"application/json"})
    for _ in range(100):
        if children(proc):
            break
        time.sleep(.01)
    assert len(children(proc)) == 1
    abandoned.close()
    for path in ("second", "third"):
        report = post(conn, body(path), 200, mime="application/json; charset=utf-8")
        assert report["target"]["normalizedUrl"] == "http://fixture.invalid/" + path
        assert report["target"]["finalUrl"] == "http://fixture.invalid/" + path
        time.sleep(1)
    print("chunked body limit and disconnect isolation verified")

with service() as proc, contextlib.closing(client()) as conn:
    for i in range(10000):
        post(conn, b"{}", 400, f"10.0.{i//256}.{i%256}")
    assert post(conn, b"", 429)["error"]["code"] == "RATE_LIMITED"
    assert not children(proc)

    # A rejected body can leave unread bytes. Never reuse this socket.
    with contextlib.closing(client()) as rejected:
        assert post(rejected, b"{}", 429)["error"]["code"] == "RATE_LIMITED"

    def burst():
        with contextlib.closing(client()) as c:
            for _ in range(500):
                assert post(c, b"", 429)["error"]["code"] == "RATE_LIMITED"

    latencies = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        pending = [pool.submit(burst) for _ in range(8)]
        while any(not p.done() for p in pending):
            start = time.monotonic()
            health(conn)
            latencies.append(1000*(time.monotonic()-start))
        for p in pending:
            p.result()
    latencies.sort()
    assert len(latencies) >= 10
    p95 = latencies[int(.95*len(latencies))]
    print(f"10000 clients, 4000 POSTs, {len(latencies)} health samples, p95 {p95:.2f} ms max {max(latencies):.2f} ms")
    assert p95 < 150
