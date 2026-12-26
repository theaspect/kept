"""Upload the built sdist and wheel to PyPI with the standard library alone, by trusted publishing: in GitHub Actions,
the workflow's OpenID Connect token is traded for a short-lived PyPI token, so no password or API token is kept
anywhere. publish.yml runs it when a GitHub release is published.

    python publish.py --tag v0.1.0 dist/plugpoints-0.1.0.tar.gz dist/plugpoints-0.1.0-py3-none-any.whl

The release's tag must be the version pyproject.toml says, with a "v". Each file goes up with its metadata, read from
the file itself (the wheel's METADATA, the sdist's PKG-INFO), as PyPI's upload API takes it.
"""

import base64
import email.parser
import hashlib
import json
import os
import sys
import tarfile
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import build_backend  # noqa: E402

PYPI = "https://pypi.org"
UPLOAD = "https://upload.pypi.org/legacy/"
# headers used more than once, and the upload API's name for each
MANY = {
    "classifier": "classifiers",
    "project-url": "project_urls",
    "license-file": "license_files",
    "requires-dist": "requires_dist",
    "provides-extra": "provides_extra",
    "platform": "platform",
    "dynamic": "dynamic",
}


def metadata_of(path: Path) -> str:
    """The core metadata inside a built file."""
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as z:
            return z.read(next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))).decode()
    with tarfile.open(path) as tar:
        member = next(m for m in tar.getmembers() if m.name.count("/") == 1 and m.name.endswith("/PKG-INFO"))
        extracted = tar.extractfile(member)
        assert extracted is not None
        return extracted.read().decode()


def form_fields(path: Path) -> list[tuple[str, str]]:
    """The upload's fields for a built file: what it is, its digest, and its metadata."""
    message = email.parser.Parser().parsestr(metadata_of(path))
    wheel = path.suffix == ".whl"
    fields = [
        (":action", "file_upload"),
        ("protocol_version", "1"),
        ("filetype", "bdist_wheel" if wheel else "sdist"),
        ("pyversion", "py3" if wheel else "source"),
        ("sha256_digest", hashlib.sha256(path.read_bytes()).hexdigest()),
    ]
    for key, value in message.items():
        name = key.lower()
        fields.append((MANY.get(name, name.replace("-", "_")), value))
    body = message.get_payload()
    if isinstance(body, str) and body.strip():
        fields.append(("description", body))
    return fields


def multipart(fields: list[tuple[str, str]], path: Path) -> tuple[bytes, str]:
    """The request body (multipart/form-data) and its content type."""
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields:
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode() + value.encode() + b"\r\n"
        )
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="content"; filename="{path.name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n".encode()
        + path.read_bytes()
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def check_tag(tag: str) -> None:
    """The release's tag is the version being published."""
    version = build_backend.project()["version"]
    if tag != f"v{version}":
        raise SystemExit(f"the tag {tag!r} is not v{version}, the version in pyproject.toml")


def json_request(url: str, data: dict | None = None, headers: dict | None = None) -> dict:
    body = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def pypi_token() -> str:
    """A short-lived PyPI token for this workflow run, from GitHub's OpenID Connect token (trusted publishing)."""
    asking, bearer = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"), os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not asking or not bearer:
        raise SystemExit("not in a GitHub Actions job with `id-token: write`: no trusted publishing")
    audience = json_request(f"{PYPI}/_/oidc/audience")["audience"]
    oidc = json_request(f"{asking}&audience={audience}", headers={"Authorization": f"bearer {bearer}"})["value"]
    try:
        token = json_request(f"{PYPI}/_/oidc/mint-token", {"token": oidc})["token"]
    except urllib.error.HTTPError as error:
        raise SystemExit(f"PyPI refused the trusted publisher: {error.read().decode(errors='replace')}") from None
    print(f"::add-mask::{token}")
    return token


def upload(path: Path, token: str) -> None:
    body, content_type = multipart(form_fields(path), path)
    login = base64.b64encode(f"__token__:{token}".encode()).decode()
    request = urllib.request.Request(
        UPLOAD, data=body, headers={"Content-Type": content_type, "Authorization": f"Basic {login}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            print(f"{path.name}: uploaded ({response.status})")
    except urllib.error.HTTPError as error:
        raise SystemExit(
            f"{path.name}: PyPI said {error.code}: {error.read().decode(errors='replace')[:2000]}"
        ) from None


def main(argv: list[str]) -> int:
    if "--tag" not in argv or len(argv) < 3:
        print(__doc__)
        return 2
    i = argv.index("--tag")
    check_tag(argv[i + 1])
    files = [Path(a) for a in argv[:i] + argv[i + 2 :]]
    files.sort(key=lambda p: p.suffix != ".gz")  # the sdist first, as PyPI suggests
    token = pypi_token()
    for path in files:
        upload(path, token)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
