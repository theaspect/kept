"""Vendor the frontend's libraries (Q74, ALLOWLIST.md: Lit, Web Awesome) into src/kept/viewer/web/vendor/.

    python scripts\\vendor_web.py

Each npm tarball is checked against the integrity pinned HERE (not the registry's word at fetch time) before it is
opened; it is unpacked with tarfile's "data" filter (nothing outside the target, no links or devices); only the
browser files are kept; and every kept file's SHA-256 goes to vendor/MANIFEST.json, which a test checks. To upgrade:
a new version needs its own yes in ALLOWLIST.md, then its version and integrity here.
"""

import base64
import hashlib
import io
import json
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "src" / "kept" / "viewer" / "web" / "vendor"

# (npm name, version, integrity, folder under vendor/, keep: a path inside the package -> kept?)
PACKAGES = [
    (
        "lit",
        "3.3.3",
        "sha512-fycuvZg/hkpozL00lm1pEJH5nN/lr9ZXd6mJI2HSN4+Bzc+LDNdEApJ6HFbPkdFNHLvOplIIuJvxkS4XUxqirw==",
        "lit",
    ),
    (
        "lit-html",
        "3.3.3",
        "sha512-el8M6jK2o3RXBnrSHX3ZKrsN8zEV63pSExTO1wYJz7QndGYZ8353e2a5PPX+qHe2aGayfnchQmkAojaWAREOIA==",
        "lit-html",
    ),
    (
        "lit-element",
        "4.2.2",
        "sha512-aFKhNToWxoyhkNDmWZwEva2SlQia+jfG0fjIWV//YeTaWrVnOxD89dPKfigCUspXFmjzOEUQpOkejH5Ly6sG0w==",
        "lit-element",
    ),
    (
        "@lit/reactive-element",
        "2.1.2",
        "sha512-pbCDiVMnne1lYUIaYNN5wrwQXDtHaYtg7YEFPeW+hws6U47WeFvISGUWekPGKWOP1ygrs0ef0o1VJMk1exos5A==",
        "@lit/reactive-element",
    ),
    (
        "@awesome.me/webawesome",
        "3.15.0",
        "sha512-r2RWOu/QAaTShbTy3QfpOw+j2Mc7z+iY/PA1rBbsmrWOm2DMv7K2wNYe4IXt6TgTswkrKuQM19RCGC5FJh7GFg==",
        "webawesome",
    ),
]
LIT_SKIP = ("development/", "node/")
WA_SKIP = ("translations/", "react/", "ssr/", "skills/", "types/")
WA_SKIP_FILES = (
    "llms.txt",
    "custom-elements.json",
    "web-types.json",
    "vscode.html-custom-data.json",
    "awesome.css",
)  # that theme imports fonts from fonts.bunny.net: never vendored


def keep(npm_name: str, inside: str) -> str | None:
    """The path to keep under the package's vendor folder, or None. `inside`: the path within the tarball's package/."""
    if inside.endswith((".d.ts", ".map", ".d.ts.map")) or inside in ("package.json", "README.md"):
        return None
    if inside.startswith("LICENSE"):
        return inside  # each library's licence travels with it
    if npm_name == "@awesome.me/webawesome":
        if not inside.startswith("dist-cdn/"):
            return None
        rest = inside[len("dist-cdn/") :]
        if rest.startswith(WA_SKIP) or rest.split("/")[-1] in WA_SKIP_FILES:
            return None
        return rest
    if inside.startswith(LIT_SKIP) or not inside.endswith(".js"):
        return None
    return inside


def fetch(npm_name: str, version: str, integrity: str) -> bytes:
    url = f"https://registry.npmjs.org/{npm_name}/-/{npm_name.split('/')[-1]}-{version}.tgz"
    with urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "kept vendoring"}), timeout=120
    ) as response:
        data = response.read()
    algorithm, _, expected = integrity.partition("-")
    if base64.b64encode(hashlib.new(algorithm, data).digest()).decode() != expected:
        raise SystemExit(f"{npm_name} {version}: the tarball does not match the pinned integrity: refused")
    return data


def main() -> int:
    manifest: dict[str, str] = {}
    staging = VENDOR.with_name("vendor.new")
    shutil.rmtree(staging, ignore_errors=True)
    for npm_name, version, integrity, folder in PACKAGES:
        data = fetch(npm_name, version, integrity)
        kept = 0
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            for member in archive.getmembers():
                if not member.isfile() or not member.name.startswith("package/"):
                    continue
                target = keep(npm_name, member.name[len("package/") :])
                if target is None:
                    continue
                checked = tarfile.data_filter(member, str(staging))  # refuses paths outside, links, devices
                stream = archive.extractfile(checked)
                if stream is None:  # only links and folders have none, and only regular files come this far
                    raise ValueError(f"{npm_name}: {member.name} has no content")
                content = stream.read()
                out = staging / folder / target
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(content)
                manifest[f"{folder}/{target}"] = hashlib.sha256(content).hexdigest()
                kept += 1
        print(f"{npm_name} {version}: integrity ok, {kept} files kept")
    (staging / "MANIFEST.json").write_text(json.dumps(dict(sorted(manifest.items())), indent=1), encoding="utf-8")
    if VENDOR.exists():
        shutil.rmtree(VENDOR)  # fails loudly if a file is in use: the old copy then stays beside vendor.new
    staging.rename(VENDOR)
    total = sum((VENDOR / p).stat().st_size for p in manifest)
    print(f"vendored {len(manifest)} files, {total / 1e6:.1f} MB, into {VENDOR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
