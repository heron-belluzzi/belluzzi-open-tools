use axum::{
    body::to_bytes,
    extract::{Request, State},
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    routing::{get, post},
    Json, Router,
};
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    process::Stdio,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};
use tokio::{io::AsyncWriteExt, process::Command, sync::Semaphore, time::timeout};
use tower::ServiceExt;
use tower_http::services::{ServeDir, ServeFile};

#[derive(Default)]
struct Rates(HashMap<String, (Instant, u8)>);
impl Rates {
    fn admit(&mut self, key: &str, now: Instant) -> Result<(), u64> {
        self.0.retain(|_, v| v.0 > now);
        if self.0.len() >= 10000 && !self.0.contains_key(key) {
            return Err(10);
        }
        let (end, n) = self
            .0
            .entry(key.into())
            .or_insert((now + Duration::from_secs(600), 0));
        if *n >= 10 {
            return Err((*end - now).as_secs_f64().ceil() as u64);
        }
        *n += 1;
        Ok(())
    }
}
struct Limits {
    rates: Mutex<Rates>,
    slots: Arc<Semaphore>,
}
fn header<'a>(h: &'a HeaderMap, name: &str) -> &'a str {
    h.get(name).and_then(|v| v.to_str().ok()).unwrap_or("")
}
fn error(code: &str, status: u16, retry: u64) -> Response {
    let mut r = (
        StatusCode::from_u16(status).unwrap(),
        Json(json!({"error":{"code":code}})),
    )
        .into_response();
    if retry > 0 {
        r.headers_mut().insert("retry-after", retry.into());
    }
    r
}
async fn analyze(url: &str) -> std::io::Result<Value> {
    let mut child = Command::new("node")
        .arg("build/edge/analyze.js")
        .kill_on_drop(true)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()?;
    child
        .stdin
        .take()
        .unwrap()
        .write_all(serde_json::to_string(url)?.as_bytes())
        .await?;
    let out = child.wait_with_output().await?;
    if !out.status.success() {
        return Err(std::io::Error::other("analysis failed"));
    }
    Ok(serde_json::from_slice(&out.stdout)?)
}
async fn check(State(l): State<Arc<Limits>>, req: Request) -> Response {
    let h = req.headers();
    let invalid = || error("INVALID_URL", 400, 0);
    if !header(h, "content-type")
        .to_ascii_lowercase()
        .starts_with("application/json")
        || header(h, "content-length").parse::<u64>().unwrap_or(0) > 4096
    {
        return invalid();
    }
    let key = header(h, "x-real-ip");
    if let Err(t) = l.rates.lock().unwrap().admit(key, Instant::now()) {
        return error("RATE_LIMITED", 429, t);
    }
    let Ok(slot) = l.slots.clone().try_acquire_owned() else {
        return error("BUSY", 429, 10);
    };
    let Ok(Ok(bytes)) = timeout(Duration::from_secs(5), to_bytes(req.into_body(), 4096)).await
    else {
        return invalid();
    };
    let Ok(b) = serde_json::from_slice::<Value>(&bytes) else {
        return invalid();
    };
    let Some(url) = b["url"]
        .as_str()
        .filter(|s| !s.is_empty())
        .map(str::to_owned)
    else {
        return invalid();
    };
    // Retain the slot until the subprocess exits even if the client disconnects.
    let result = tokio::spawn(async move {
        let _slot = slot;
        timeout(Duration::from_secs(18), analyze(&url)).await
    })
    .await;
    match result {
        Ok(Ok(Ok(v))) => match v["error"]["code"].as_str() {
            None => Json(v).into_response(),
            Some(c) => error(
                c,
                match c {
                    "INVALID_URL" | "PORT_NOT_ALLOWED" => 400,
                    "TARGET_BLOCKED" => 403,
                    "TIMEOUT" => 408,
                    "RESPONSE_TOO_LARGE" => 413,
                    _ => 502,
                },
                0,
            ),
        },
        Ok(Err(_)) => error("TIMEOUT", 408, 0),
        _ => error("TARGET_UNREACHABLE", 502, 0),
    }
}
fn preferred(s: &str) -> &str {
    let mut best = ("pt", 0.0);
    for entry in s.split(',') {
        let mut parts = entry.trim().split(';');
        let lang = parts.next().unwrap_or("").split('-').next().unwrap_or("");
        let q = parts
            .find_map(|p| p.trim().strip_prefix("q="))
            .map_or(1., |v| v.parse::<f64>().unwrap_or(0.));
        if q.is_finite() && q > best.1 && matches!(lang, "pt" | "en") {
            best = (lang, q)
        }
    }
    best.0
}
const TOOLS: [&str; 5] = ["qr", "pass", "data", "utm", "check"];
async fn files(mut req: Request) -> Response {
    let path = req.uri().path().to_owned();
    let h = req.headers();
    let host = header(h, "host")
        .split(':')
        .next()
        .unwrap_or("")
        .to_ascii_lowercase();
    let accept = header(h, "accept-language").to_ascii_lowercase();
    let mut lang = preferred(&accept);
    let query = req
        .uri()
        .query()
        .map(|q| format!("?{q}"))
        .unwrap_or_default();
    let mut cookie = None;
    if !path.contains('.') && !path.starts_with("/_next/") && !path.starts_with("/api/") {
        if let Some(alias) = host
            .strip_suffix(".belluzzi.dev")
            .filter(|s| TOOLS.contains(s))
        {
            return (
                StatusCode::TEMPORARY_REDIRECT,
                [
                    (
                        "location",
                        format!("https://tools.belluzzi.dev/{lang}/{alias}{query}"),
                    ),
                    ("vary", "Accept-Language".into()),
                ],
            )
                .into_response();
        }
        let pref = header(h, "cookie")
            .split(';')
            .find_map(|v| v.trim().strip_prefix("NEXT_LOCALE="))
            .filter(|s| matches!(*s, "pt" | "en"));
        let clean = path.trim_matches('/');
        if clean.is_empty() || TOOLS.contains(&clean) {
            lang = pref.unwrap_or(lang);
            let suffix = if clean.is_empty() { "" } else { &path };
            return (
                StatusCode::TEMPORARY_REDIRECT,
                [
                    ("location", format!("/{lang}{suffix}{query}")),
                    ("vary", "Cookie, Accept-Language".into()),
                ],
            )
                .into_response();
        }
        let (locale, slug) = clean.split_once('/').unwrap_or((clean, ""));
        if matches!(locale, "pt" | "en") {
            if pref.unwrap_or(lang) != locale {
                cookie = Some(format!("NEXT_LOCALE={locale}; Path=/; SameSite=Lax"))
            }
            if slug.is_empty() || TOOLS.contains(&slug) {
                *req.uri_mut() = format!("/{clean}.html").parse().unwrap();
            }
        }
    }
    let mut r = ServeDir::new("out")
        .append_index_html_on_directories(false)
        .not_found_service(ServeFile::new("out/404.html"))
        .oneshot(req)
        .await
        .unwrap()
        .into_response();
    if path.starts_with("/_next/static/") && r.status().is_success() {
        r.headers_mut().insert("cache-control", "public,max-age=31536000,immutable".parse().unwrap());
    }
    if let Some(c) = cookie {
        r.headers_mut().insert("set-cookie", c.parse().unwrap());
    }
    if path.ends_with("/opengraph-image") {
        r.headers_mut()
            .insert("content-type", "image/png".parse().unwrap());
    }
    r
}
async fn health() -> Json<Value> {
    let package: Value = serde_json::from_str(include_str!("../../package.json")).unwrap();
    Json(json!({"status":"ok","service":"belluzzi-open-tools","version":package["version"]}))
}

async fn security_headers(mut r: Response) -> Response {
    r.headers_mut().entry("cache-control").or_insert("no-store".parse().unwrap());
    for (name, value) in [
        ("content-security-policy", "default-src 'self'; base-uri 'self'; connect-src 'self'; font-src 'self'; form-action 'self'; frame-ancestors 'none'; img-src 'self' data: blob:; object-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; upgrade-insecure-requests"),
        ("referrer-policy", "strict-origin-when-cross-origin"),
        ("x-content-type-options", "nosniff"),
        ("x-frame-options", "DENY"),
        ("x-dns-prefetch-control", "off"),
        ("permissions-policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
    ] {
        r.headers_mut().insert(name, value.parse().unwrap());
    }
    r
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let limits = Arc::new(Limits {
        rates: Mutex::default(),
        slots: Arc::new(Semaphore::new(2)),
    });
    let app = Router::new()
        .route("/api/site-check", post(check))
        .route("/api/health", get(health))
        .fallback(files)
        .with_state(limits)
        .layer(axum::middleware::map_response(security_headers));
    let port = std::env::var("TOOLS_PORT").unwrap_or_else(|_| "3000".into());
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", port.parse::<u16>().unwrap()))
        .await
        .unwrap();
    axum::serve(listener, app).await.unwrap();
}
#[test]
fn limits() {
    let mut rates = Rates::default();
    let t = Instant::now();
    for _ in 0..10 {
        assert!(rates.admit("a", t).is_ok());
    }
    assert_eq!(rates.admit("a", t), Err(600));
    assert!(rates.admit("b", t).is_ok());
    assert!(rates.admit("a", t + Duration::from_secs(600)).is_ok());
    assert_eq!(preferred("fr,en-us;q=0.8,pt;q=0.7"), "en");
}

