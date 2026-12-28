"""Run sequentially in the same disposable Linux job, never against a live host."""
import json, os, pathlib, re, signal, subprocess, sys, threading, time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from concurrent.futures import ThreadPoolExecutor

mode = sys.argv[1]
cmd = ["node",".next/standalone/server.js"] if mode == "next" else ["edge/target/release/tools-edge"]
env = dict(os.environ, HOSTNAME="127.0.0.1", PORT="3000",
           NODE_OPTIONS="--require="+os.path.abspath("edge/mock.cjs"))
if mode=="single": env["TOOLS_ONE_SHOT"]="1"
if mode=="edge": env["TOOLS_LAZY"]="1"
boot = time.monotonic()
proc = subprocess.Popen(cmd, env=env, start_new_session=True)
def fetch(path, data=None, status=200, client="192.0.2.1", navigation=False):
    req = Request("http://127.0.0.1:3000"+path, data, {"Content-Type":"application/json","X-Real-IP":client})
    if navigation: req.add_header("Sec-Fetch-Dest", "document")
    try:
        res = urlopen(req,timeout=20)
    except HTTPError as err:
        res = err
    with res:
        raw = res.read()
        assert res.status == status, (res.status,raw[:100])
        return raw

def sample(pid):
    base = pathlib.Path("/proc")/str(pid)
    try:
        pss = int(re.search(r"^Pss:\s+(\d+)",(base/"smaps_rollup").read_text(),re.M)[1])
        children = set(c for f in base.glob("task/*/children") for c in f.read_text().split())
        return pss + sum(sample(c) for c in children)
    except (OSError,TypeError):
        return 0

def children(pid):
    return {int(c) for f in pathlib.Path(f"/proc/{pid}").glob("task/*/children")
            for c in f.read_text().split()}

def ticks(pid=None):
    pid=pid or proc.pid
    fields = pathlib.Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()
    # Include live children and those already waited for by the parent.
    return sum(map(int,fields[11:15])) / os.sysconf("SC_CLK_TCK") + sum(ticks(c) for c in children(pid))

def normalize(x):
    if isinstance(x,dict):
        return {k:normalize(v) for k,v in x.items() if k not in ("durationMs","responseTimeMs","analyzedAt")}
    if isinstance(x,list): return list(map(normalize,x))
    if isinstance(x,str): return re.sub(r"\d+ ms","N ms",x)
    return x

samples=[]
stop=threading.Event()
def monitor():
    while not stop.wait(.01): samples.append(sample(proc.pid))
try:
    for _ in range(100):
        assert proc.poll() is None
        try:
            fetch("/api/health")
            break
        except OSError: time.sleep(.1)
    print(mode, "boot ms", round((time.monotonic()-boot)*1000,2), "boot tree CPU s", ticks(), flush=True)
    paths = ["/"+lang+slug for lang in ("pt","en") for slug in ("","/pass","/check","/data","/utm","/qr")]
    for path in paths: assert b"<html" in fetch(path)
    time.sleep(1)
    idle=sample(proc.pid)
    start=ticks()
    for path in paths*20: fetch(path)
    pages=ticks()-start
    thread=threading.Thread(target=monitor)
    thread.start()
    start=ticks()
    reports=[]
    times=[]
    for i in range(4):
        begin=time.monotonic()
        reports.append(normalize(json.loads(fetch("/api/site-check",b'{"url":"http://fixture.invalid/"}'))))
        times.append(round(1000*(time.monotonic()-begin),1))
        if i==0: cold=ticks()-start
    time.sleep(.05)
    cpu=ticks()-start
    stop.set()
    thread.join()
    assert idle and samples
    print(mode,"idle MiB",round(idle/1024,2),"peak MiB",round(max(samples)/1024,2),
          "240 pages CPU s",round(pages,3),"4 checks CPU s",round(cpu,3),
          "cold CPU s",round(cold,3),"latency ms",times,flush=True)
    start=ticks()
    for i in range(10):
        data=json.dumps({"url":f"http://fixture.invalid/?case={i}"}).encode()
        report=json.loads(fetch("/api/site-check",data,200,"192.0.2.7"))
        assert report["target"]["normalizedUrl"].endswith(f"?case={i}")
    print(mode,"10 warm CPU s",round(ticks()-start,3),flush=True)
    tls=normalize(json.loads(fetch("/api/site-check",b'{"url":"https://fixture.invalid/"}',200,"192.0.2.5")))
    assert tls["tls"]["issuer"]=="Synthetic" and tls["tls"]["protocol"]=="TLSv1.3"
    samples.clear()
    stop.clear()
    thread=threading.Thread(target=monitor)
    thread.start()
    start=ticks()
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending=[pool.submit(fetch,"/api/site-check",b'{"url":"http://fixture.invalid/slow"}',200,"192.0.2.3") for _ in range(2)]
        time.sleep(.25)
        assert json.loads(fetch("/api/site-check",b"{}",429,"192.0.2.3"))["error"]["code"]=="BUSY"
        for future in pending: future.result()
    stop.set()
    thread.join()
    print(mode,"two concurrent peak MiB",round(max(samples)/1024,2),"CPU s",round(ticks()-start,3),flush=True)
    if mode=="edge": assert len(children(proc.pid))==2
    time.sleep(7)
    print(mode,"after 7s MiB",round(sample(proc.pid)/1024,2),flush=True)
    if mode=="resident": assert len(children(proc.pid))==2
    elif mode!="next": assert not children(proc.pid)
    ref=pathlib.Path("build-reference.json")
    if mode=="next": ref.write_text(json.dumps([reports[0],tls]))
    else:
        baseline,secure=json.loads(ref.read_text())
        assert all(r == baseline for r in reports) and secure==tls, reports[0]
        for body,status in [(b"x"*4097,400),(b"{}",400),(b'{"url":"http://127.0.0.1"}',403),
                            (b'{"url":"http://localhost"}',403),(b'{"url":"http://fixture.invalid:8080"}',400)]:
            fetch("/api/site-check",body,status)
        for _ in range(2): fetch("/api/site-check",b"{}",400)
        assert json.loads(fetch("/api/site-check",b"{}",429))["error"]["code"]=="RATE_LIMITED"
        api="/api/site-check"
        other="192.0.2.2"
        for target,status,code in [
            ("mixed.invalid",403,"TARGET_BLOCKED"),
            ("fixture.invalid/redirect",403,"TARGET_BLOCKED"),
            ("fixture.invalid/oversize",413,"RESPONSE_TOO_LARGE"),
        ]:
            data=json.dumps({"url":"http://"+target}).encode()
            assert json.loads(fetch(api,data,status,other))["error"]["code"]==code
        fetch(api,b"{}",400,other)
        if mode=="edge":
            fetch(api,b'{"url":"http://fixture.invalid/hang"}',408,other)
            assert not children(proc.pid)
            fetch(api,b'{"url":"http://fixture.invalid/"}',200,other)
            first=children(proc.pid)
            assert len(first)==1
            for i in range(19):
                fetch(api,b'{"url":"http://fixture.invalid/"}',200,f"192.0.2.{20+i//10}")
                if i<18: assert children(proc.pid)==first
            assert not children(proc.pid)
            print("timeout recovery and 20-job retirement verified",flush=True)
        if mode=="resident":
            time.sleep(1)
            before=children(proc.pid)
            assert len(before)==2
            fetch(api,b'{"url":"http://fixture.invalid/hang"}',408,other)
            time.sleep(1)
            assert len(before & children(proc.pid))==1
            first=children(proc.pid)
            assert len(first)==2
            for i in range(20):
                fetch(api,b'{"url":"http://fixture.invalid/"}',200,f"192.0.2.{20+i//10}")
                if i<19: assert children(proc.pid)==first
            assert len(first & children(proc.pid))==1
            time.sleep(1)
            assert len(children(proc.pid))==2
            print("resident timeout recovery and 20-job retirement verified",flush=True)
    # Separate clients keep the benchmark below the per-IP limiter.
    # Both implementations start each series with the HTTP server warm.
    def timed(path, client):
        begin = time.monotonic()
        data = json.dumps({"url": "http://fixture.invalid/" + path}).encode()
        report = json.loads(fetch(api_path, data, 200, client))
        assert report["target"]["normalizedUrl"] == "http://fixture.invalid/" + path
        return round((time.monotonic() - begin) * 1000, 2)

    def series(index, name, batches, width, gap, navigation=False):
        if mode == "resident": assert len(children(proc.pid)) == 2
        elif mode != "next":
            assert not children(proc.pid)
        pages = [] if name == "post-idle" else paths
        points = []
        done = threading.Event()

        def observe():
            while not done.wait(.025):
                value = sample(proc.pid)
                if value:
                    points.append((time.monotonic(), value))

        watcher = threading.Thread(target=observe)
        latencies = []
        lifetimes = []
        start = ticks()
        begin = time.monotonic()
        points.append((begin, sample(proc.pid)))
        watcher.start()
        try:
            with ThreadPoolExecutor(max_workers=width) as pool:
                for batch in range(batches):
                    due = time.monotonic() + (gap if batch else 0)
                    for page in pages:
                        fetch(page, navigation=navigation)
                    if navigation and not batch:
                        time.sleep(.25)
                    time.sleep(max(0, due - time.monotonic()))
                    path = "slow" if width == 2 else ""
                    jobs = [pool.submit(timed, path, f"198.18.{index}.{batch*width+j+1}")
                            for j in range(width)]
                    for job in jobs:
                        try:
                            latencies.append(job.result())
                        except Exception:
                            print(mode, name, trial, "request error", batch, flush=True)
                            raise
                    lifetimes.append(sorted(children(proc.pid)))
            # Include teardown and the same idle window for the original.
            time.sleep(7)
            if mode == "resident": assert len(children(proc.pid)) == 2
            elif mode != "next":
                assert not children(proc.pid)
        finally:
            done.set()
            watcher.join()
        cpu = ticks() - start
        end = time.monotonic()
        points.append((end, sample(proc.pid)))
        assert points[0][1] and points[-1][1]
        area = sum((b[0]-a[0])*(a[1]+b[1])/2048 for a,b in zip(points, points[1:]))
        print("mixed", json.dumps(dict(
            mode=mode, scenario=name, trial=trial, errors=0, pages=batches*len(pages), checks=len(latencies),
            cpu_s=round(cpu,3), elapsed_s=round(end-begin,3),
            first_ms=latencies[0], last_ms=latencies[-1], p95_ms=sorted(latencies)[(95*len(latencies)-1)//100],
            latency_ms=latencies, tree_peak_MiB=round(max(v for _,v in points)/1024,2),
            tree_end_MiB=round(points[-1][1]/1024,2), tree_MiB_s=round(area,2),
            tree_avg_MiB=round(area/(end-begin),2), samples=len(points),
            workers_seen=len({pid for group in lifetimes for pid in group})
        )), flush=True)

    api_path = "/api/site-check"
    if mode in ("next", "resident"):
        for trial in range(2):
            before = children(proc.pid)
            idle_cpu = ticks()
            time.sleep(60)
            assert before == children(proc.pid)
            print(mode, "60s idle CPU s", round(ticks()-idle_cpu,3),
                  "tree MiB", round(sample(proc.pid)/1024,2), flush=True)
            series(30+trial, "post-idle", 21, 1, 0)
    if mode != "single":
        for trial in range(2):
            offset = trial * 10
            for index, pause in enumerate((4.9, 5.0, 5.1, 6.3)):
                series(offset+index, f"gap-{pause}", 5, 1, pause)
            series(offset+4, "retire-21", 21, 1, 0)
            series(offset+5, "double", 11, 2, 0)
            series(offset+6, "navigation-5", 5, 1, 5, True)

finally:
    stop.set()
    if proc.poll() is None: os.killpg(proc.pid,signal.SIGTERM)
    proc.wait(timeout=10)
