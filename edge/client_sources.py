"""Inventory emitted JavaScript only. Never ship the CI source maps."""
import json
from pathlib import Path
from urllib.parse import unquote


def sources(data):
    yield from data.get("sources", [])
    for section in data.get("sections", []):
        yield from sources(section["map"])


out = Path("out")
maps = list(out.rglob("*.js.map"))
modules = set()
for path in maps:
    for source in sources(json.loads(path.read_bytes())):
        modules.add(unquote(source).replace("\\", "/"))
assert maps and any("node_modules/next/" in s for s in modules), "Missing client maps"
for path in out.rglob("*.map"):
    path.unlink()
print(f"Audited {len(maps)} JS maps and {len(modules)} sources")
Path("build/client-sources.json").write_text(json.dumps(sorted(modules)))
