//! Validate the pipe boundary before forwarding a report or retaining its producer.
use serde_json::Value;

fn text(v: &Value) -> bool {
    v.as_str().is_some_and(|s| !s.is_empty())
}
fn strings(v: &Value) -> bool {
    v.as_array().is_some_and(|a| a.iter().all(Value::is_string))
}
fn resource(v: &Value) -> bool {
    text(&v["url"])
        && matches!(v["status"].as_str(), Some("available" | "missing" | "invalid" | "error" | "too_large"))
        && v.get("statusCode").is_none_or(Value::is_u64)
}
fn agents(a: &Value) -> bool {
    let html = &a["initialHtml"];
    let data = &a["structuredData"];
    matches!(a["profile"].as_str(), Some("website" | "developer_api" | "agent_service"))
        && a["policies"].as_array().is_some_and(|rows| rows.iter().all(|p| {
            text(&p["provider"]) && text(&p["crawler"]) && p["source"] == "robots"
                && matches!(p["purpose"].as_str(), Some("search" | "user_action" | "training"))
                && matches!(p["decision"].as_str(), Some("allowed" | "blocked" | "not_declared" | "unavailable" | "invalid"))
        }))
        && ["meta", "headers", "conflicts"].iter().all(|k| strings(&a["pageDirectives"][*k]))
        && ["textLength", "semanticLandmarks", "discoverableLinks"].iter().all(|k| html[*k].is_u64())
        && html["appShellSuspected"].is_boolean()
        && data["valid"].is_u64() && data["invalid"].is_u64() && strings(&data["types"])
        && resource(&a["llms"]) && a["llms"]["experimental"] == true
        && a["llms"]["valid"].is_boolean() && a["llms"]["links"].is_u64()
        && a["llms"]["hasFullVersion"].is_boolean()
        && resource(&a["agentCard"]) && a["agentCard"]["valid"].is_boolean()
        && strings(&a["signals"])
}

pub fn valid(v: &Value) -> bool {
    if let Some(error) = v.get("error") {
        return v.as_object().is_some_and(|o| o.len() == 1)
            && matches!(error["code"].as_str(), Some("INVALID_URL" | "TARGET_BLOCKED" |
                "PORT_NOT_ALLOWED" | "TIMEOUT" | "RESPONSE_TOO_LARGE" | "TARGET_UNREACHABLE"));
    }
    let Some(checks) = v["checks"].as_array() else { return false };
    let target = &v["target"];
    let statuses = ["pass", "fail", "warning", "info"];
    !checks.is_empty() && checks.iter().all(|c| {
        text(&c["id"]) && c.get("value").is_none_or(Value::is_string)
            && matches!(c["category"].as_str(), Some("http" | "tls" | "headers" | "seo" | "indexing" | "agents"))
            && c["status"].as_str().is_some_and(|s| statuses.contains(&s))
    })
    && statuses.iter().all(|s| v["summary"][*s].as_u64() ==
        Some(checks.iter().filter(|c| c["status"] == *s).count() as u64))
    && text(&v["analyzedAt"]) && v["durationMs"].is_u64()
    && text(&target["normalizedUrl"]) && text(&target["finalUrl"])
    && target["status"].is_u64() && target["responseTimeMs"].is_u64()
    && v["tls"]["enabled"].is_boolean()
    && v["redirects"].as_array().is_some_and(|rows| rows.len() <= 5 &&
        rows.iter().all(|r| text(&r["url"]) && r["status"].is_u64() && r["durationMs"].is_u64()))
    && resource(&v["resources"]["robots"]) && resource(&v["resources"]["sitemap"])
    && agents(&v["agents"])
}
