"""Gather notices from locked sources already fetched by Cargo/npm."""
import json
import shutil
import subprocess
import sys
from pathlib import Path


def notices(root, dest):
    files = [p for p in root.iterdir() if p.is_file() and
             p.name.lower().startswith(("license", "licence", "copying", "notice", "copyright"))]
    if not files:
        files = [p for p in root.iterdir() if p.is_file() and p.name.lower().startswith("readme")]
    for source in sorted(files):
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest / source.name)
    return [p.name for p in sorted(files)]


def rust(dest):
    metadata = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--locked", "--format-version", "1", "--manifest-path", "edge/Cargo.toml"]))
    for pkg in metadata["packages"]:
        if not pkg["source"]:
            continue
        name = pkg["name"] + "-" + pkg["version"]
        root = Path(pkg["manifest_path"]).parent
        files = notices(root, dest / name)
        if not files:
            raise RuntimeError("Missing Rust notices for " + name)
        yield [name, pkg.get("license"), files]
    docs = Path(subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip()) / "share/doc/rust"
    if not notices(docs, dest / "rust-stdlib"):
        raise RuntimeError("Missing Rust toolchain license")


def npm(dest):
    packages = json.loads(Path("package-lock.json").read_text())["packages"]
    runtime = set()

    def include(path):
        if path in runtime:
            return
        runtime.add(path)
        pkg = packages[str(path)]
        for name in pkg.get("dependencies", {}):
            for base in (path, *path.parents):
                candidate = base / "node_modules" / name
                if str(candidate) in packages:
                    include(candidate)
                    break
            else:
                raise RuntimeError(f"Unresolved dependency {path}: {name}")

    for name in ("cheerio", "ipaddr.js"):
        include(Path("node_modules") / name)
    for path in sorted(runtime):
        shutil.copytree(path, dest.parent.parent / path, ignore=shutil.ignore_patterns(
            "node_modules", "test", "tests", "__tests__", "*.test.*", "*.spec.*", ".github"))
    direct = {"node_modules/" + name for name in packages[""]["dependencies"]}
    missing = []
    upstream = json.loads(Path("edge/notices/sources.json").read_text())
    modules = json.loads(Path("build/client-sources.json").read_text())
    reviewed = {}
    native = {"@img/sharp-libvips-linux-x64", "@img/sharp-libvips-linuxmusl-x64"}
    stage = dest.parent.parent
    assert not list((stage / "out").rglob("*.map"))
    for path, pkg in sorted(packages.items()):
        root = Path(path)
        if not path or pkg.get("dev") or not root.is_dir():
            continue
        files = notices(root, dest / path)
        name = path.removeprefix("node_modules/")
        if name in upstream or name in native:
            hits = [s for s in modules if path + "/" in s]
            shipped = (stage / root).is_dir()
            assert shipped == (root in runtime)
            record = {"version": pkg["version"], "runtime": shipped,
                      "client_sources": len(hits)}
            if name in native:
                assert not hits and not shipped
                assert not any((stage / "out").rglob("*.so*"))
                assert not any((stage / "out").rglob("*.node"))
            else:
                version, url = upstream[name]
                assert version == pkg["version"], name
                record["notice_source"] = url
                target = dest / path
                target.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(Path("edge/notices") / name / "LICENSE", target / "LICENSE")
                files.append("LICENSE")
            reviewed[name] = record
            print("Package evidence", name, record)
        if root in runtime and not files:
            raise RuntimeError("Missing runtime notices for " + path)
        if path in direct:
            direct.remove(path)
            if not files or not all((dest / path / f).stat().st_size for f in files):
                missing.append(path)
        if name not in native and (not files or all(f.lower().startswith("readme") for f in files)):
            print("Review client notice:", path, pkg.get("license"), files)
        yield [path, pkg["version"], pkg.get("license"), files, root in runtime]
    assert set(upstream) <= reviewed.keys()
    (dest / "reviewed.json").write_text(json.dumps(reviewed, indent=2, sort_keys=True))
    if direct or missing:
        raise RuntimeError(f"Missing direct notices: {sorted(direct)} {missing}")
    compiled = Path("node_modules/next/dist/compiled")
    for path in compiled.rglob("LICENSE*"):
        if path.is_file():
            target = dest / "next-compiled" / path.relative_to(compiled)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


if __name__ == "__main__":
    kind, directory = sys.argv[1:]
    dest = Path(directory)
    dest.mkdir(parents=True, exist_ok=True)
    index = list({"npm": npm, "rust": rust}[kind](dest))
    (dest / "index.json").write_text(json.dumps(index, indent=2) + "\n")
