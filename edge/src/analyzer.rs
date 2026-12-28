use serde_json::Value;
use std::{io, process::Stdio, sync::Arc, time::Duration};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    process::{Child, ChildStdout, Command},
    sync::Mutex,
    time::{timeout, Instant},
};

const IDLE: Duration = Duration::from_secs(6);
const DEADLINE: Duration = Duration::from_secs(18);
const MAX_JOBS: u32 = 20;
const MAX_FRAME: u64 = 4 * 1024 * 1024;

struct Worker {
    child: Child,
    output: BufReader<ChildStdout>,
    jobs: u32,
    expires: Instant,
}

impl Worker {
    fn spawn(prepare: bool) -> io::Result<Self> {
        let mut child = Command::new("node")
            .arg("build/edge/analyze.js")
            .args(prepare.then_some("--prepare"))
            .kill_on_drop(true)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()?;
        let output = BufReader::new(child.stdout.take().unwrap());
        Ok(Self { child, output, jobs: 0, expires: Instant::now() })
    }

    async fn ready() -> io::Result<Self> {
        let mut worker = Self::spawn(true)?;
        let mut ack = [0; 6];
        let read = timeout(Duration::from_secs(5), worker.output.read_exact(&mut ack)).await;
        if !matches!(read, Ok(Ok(_))) || &ack != b"ready\n" || !worker.output.buffer().is_empty() {
            worker.stop().await;
            return Err(io::Error::other("analyzer startup failed"));
        }
        Ok(worker)
    }

    async fn request(&mut self, url: &str) -> io::Result<Value> {
        let mut line = serde_json::to_vec(&serde_json::json!({"id":self.jobs,"url":url}))?;
        line.push(b'\n');
        self.child.stdin.as_mut().unwrap().write_all(&line).await?;
        let mut response = Vec::new();
        (&mut self.output).take(MAX_FRAME).read_until(b'\n', &mut response).await?;
        if !response.ends_with(b"\n") || !self.output.buffer().is_empty() {
            return Err(io::Error::other("invalid analyzer frame"));
        }
        let mut frame: Value = serde_json::from_slice(&response)?;
        let value = frame.get_mut("result").map(Value::take).unwrap_or_default();
        if frame["id"] != self.jobs || !crate::contract::valid(&value) {
            return Err(io::Error::other("invalid analyzer response"));
        }
        self.jobs += 1;
        Ok(value)
    }

    async fn stop(mut self) {
        let _ = self.child.kill().await;
        let _ = self.child.wait().await;
    }
}

type Slot = Arc<Mutex<Option<Worker>>>;

#[derive(Default)]
pub struct Pool([Slot; 2]);

impl Pool {
    fn resident() -> bool {
        std::env::var_os("TOOLS_ONE_SHOT").is_none() && std::env::var_os("TOOLS_LAZY").is_none()
    }

    pub async fn start(&self) -> io::Result<()> {
        if Self::resident() {
            let (a, b) = tokio::try_join!(Worker::ready(), Worker::ready())?;
            *self.0[0].lock().await = Some(a);
            *self.0[1].lock().await = Some(b);
        }
        Ok(())
    }

    // Keep the guard during refill. Prefer the first slot for serial loads so
    // the other can immediately serve request 21 while the first is refilled.
    async fn prepared(&self, url: &str) -> io::Result<Value> {
        let until = Instant::now() + DEADLINE;
        let acquire = async {
            tokio::select! {
                biased;
                a = self.0[0].clone().lock_owned() => a,
                b = self.0[1].clone().lock_owned() => b,
            }
        };
        let timed_out = || serde_json::json!({"error":{"code":"TIMEOUT"}});
        let Ok(mut slot) = tokio::time::timeout_at(until, acquire).await else {
            return Ok(timed_out());
        };
        let mut worker = slot.take().ok_or_else(|| io::Error::other("missing analyzer"))?;
        let result = tokio::time::timeout_at(until, worker.request(url)).await;
        if matches!(&result, Ok(Ok(v)) if v.get("error").is_none()) && worker.jobs < MAX_JOBS {
            *slot = Some(worker);
        } else {
            worker.stop().await;
            tokio::spawn(async move {
                match Worker::ready().await {
                    Ok(next) => *slot = Some(next),
                    Err(_) => {
                        // Fail closed. systemd restarts the group with bounded start limits.
                        eprintln!("analyzer refill failed");
                        std::process::exit(1);
                    }
                }
            });
        }
        result.unwrap_or_else(|_| Ok(timed_out()))
    }

    // Admission already limits requests to two. Each pipe has exactly one owner
    // until the complete response is consumed or the child is killed and reaped.
    pub async fn analyze(&self, url: &str) -> io::Result<Value> {
        if Self::resident() {
            return self.prepared(url).await;
        }
        let (slot, mut guard) = self.0.iter()
            .find_map(|s| s.try_lock().ok().map(|g| (Arc::clone(s), g)))
            .ok_or_else(|| io::Error::other("no free analyzer"))?;
        let mut worker = match guard.take() {
            Some(mut w) => {
                if w.expires <= Instant::now() || w.child.try_wait()?.is_some() {
                    w.stop().await;
                    Worker::spawn(false)?
                } else {
                    w
                }
            }
            None => Worker::spawn(false)?,
        };
        let result = timeout(DEADLINE, worker.request(url)).await;
        if !matches!(&result, Ok(Ok(v)) if v.get("error").is_none())
            || worker.jobs >= MAX_JOBS || std::env::var_os("TOOLS_ONE_SHOT").is_some()
        {
            worker.stop().await;
        } else {
            Self::park(slot, &mut guard, worker);
        }
        result.unwrap_or_else(|_| Ok(serde_json::json!({"error":{"code":"TIMEOUT"}})))
    }

    // At most one speculative child. Navigation never extends a worker's lifetime.
    pub fn prepare(&self) {
        if Self::resident() || std::env::var_os("TOOLS_ONE_SHOT").is_some() {
            return;
        }
        let slot = &self.0[0];
        if let Ok(mut guard) = slot.try_lock() {
            if guard.is_none() {
                if let Ok(worker) = Worker::spawn(false) {
                    Self::park(Arc::clone(slot), &mut guard, worker);
                }
            }
        }
    }

    fn park(slot: Slot, guard: &mut Option<Worker>, mut worker: Worker) {
        let expires = Instant::now() + IDLE;
        worker.expires = expires;
        *guard = Some(worker);
        tokio::spawn(async move {
            tokio::time::sleep_until(expires).await;
            let expired = {
                let mut guard = slot.lock().await;
                if guard.as_ref().is_some_and(|w| w.expires == expires) {
                    guard.take()
                } else {
                    None
                }
            };
            if let Some(worker) = expired {
                worker.stop().await;
            }
        });
    }
}
