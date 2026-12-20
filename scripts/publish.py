"""Publishes a kept release on GitHub (70-RELEASES, D121): the version pyproject.toml says, its zip, its description.

    python scripts/publish.py             check and build, then say what would be published: nothing leaves the PC
    python scripts/publish.py --draft     ... and make a draft release with the zip (only you see it, to review)
    python scripts/publish.py --publish   ... and tag vX.Y.Z and push the tag: GitHub's CI builds that commit and
                                          publishes the release (D178: "release should be on tag")
    --no-build                            use the zip already in dist/ (it must be this commit's)
    python scripts/publish.py --ci-release ZIP    in CI, for a pushed tag: the release from the zip it built

Checks first, all of them, and stops at the first that fails, saying why:
- on master, nothing uncommitted, and master is pushed (the release's commit is the one on GitHub);
- the version is Semantic Versioning, newer than the newest published release, and has no tag yet;
- releases/<version>.md says what changed (committed with the rest);
- the build passes every test and makes dist/kept-<version>-<commit>-win64.zip from this commit (never "-dirty").
The description is releases/<version>.md with the zip's SHA-256 under it. A version with a pre-release part
(1.1.0-rc.1) is published as a pre-release; any other becomes the latest. Asks GitHub as the repository's owner
(`gh auth token --user <owner>`), whatever account gh has active.
"""

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kept.core import build, updates

OWNER, NAME = updates.REPOSITORY.split("/")
BRANCH = "master"
NOTES = ROOT / "releases"
DIST = ROOT / "dist"


class Refused(Exception):
    """A check failed: nothing was published; the reason in words."""


def say(text: str) -> None:
    print(text, flush=True)


def run(*args: str, env: dict | None = None, check: bool = True) -> str:
    done = subprocess.run(list(args), cwd=ROOT, capture_output=True, text=True, env=env)
    if check and done.returncode:
        raise Refused(f"{' '.join(args[:3])} failed: {(done.stderr or done.stdout).strip()[-500:]}")
    return done.stdout.strip()


def git(*args: str, check: bool = True) -> str:
    return run("git", *args, check=check)


def zip_name(version: str, commit: str) -> str:
    return f"kept-{version}-{commit}-win64.zip"


def tag_of(version: str) -> str:
    return f"v{version}"


def is_prerelease(version: str) -> bool:
    return "-" in version.split("+", 1)[0]


def description(notes: str, zip_file: str, digest: str) -> str:
    """The release's description: the notes as written, then the zip's SHA-256 and how to check a download."""
    return (
        f"{notes.rstrip()}\n\n## Checksum\n\n`{zip_file}`\n\nSHA-256: `{digest}`\n\n"
        f"To check a download, in PowerShell: `(Get-FileHash {zip_file}).Hash` prints the same, in capitals.\n"
    )


def digest_of(text: str) -> str:
    """The SHA-256 a description carries."""
    return text.rsplit("SHA-256: `", 1)[1].split("`", 1)[0]


def check_repository(version: str, git=git) -> str:
    """The commit to release, after the repository's checks."""
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != BRANCH:
        raise Refused(f"on {branch}: releases are made from {BRANCH}")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise Refused("uncommitted changes: commit them first (a release is a commit)")
    git("fetch", "--quiet", "origin", BRANCH, "--tags")
    head, pushed = git("rev-parse", "HEAD"), git("rev-parse", f"origin/{BRANCH}")
    if head != pushed:
        raise Refused(f"{BRANCH} is not what GitHub has: push it first (git push origin {BRANCH})")
    if git("tag", "--list", tag_of(version)) or git("ls-remote", "--tags", "origin", tag_of(version)):
        raise Refused(f"{tag_of(version)} exists: this version is published already; raise it in pyproject.toml")
    return git("rev-parse", "--short=7", "HEAD")


def check_version(version: str, latest: str | None) -> None:
    try:
        build.parse(version)
    except ValueError:
        raise Refused(f"pyproject.toml's version {version!r} is not Semantic Versioning") from None
    if latest is not None and not build.newer(version, latest):
        raise Refused(f"{version} is not newer than the newest published release, {latest}")


def check_notes(version: str) -> str:
    path = NOTES / f"{version}.md"
    if not path.is_file() or not path.read_text(encoding="utf-8").strip():
        raise Refused(f"no release notes: write {path.relative_to(ROOT)} (what changed, for someone who reads no code)")
    return path.read_text(encoding="utf-8")


def latest_published() -> str | None:
    found = updates.check()  # GitHub's newest release (a public question, no token)
    return found["latest"]


def make_zip(version: str, commit: str, rebuild: bool) -> Path:
    target = DIST / zip_name(version, commit)
    if rebuild:
        say("Building (every part, the app, every test)...")
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "build.py")], cwd=ROOT)
        if done.returncode:
            raise Refused("the build failed (above): nothing published")
    if not target.is_file():
        raise Refused(f"{target.relative_to(ROOT)} is missing: the build did not make this commit's zip")
    return target


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def owner_env() -> dict:
    """gh and git as the repository's owner: its token from gh's own store, never printed."""
    token = run("gh", "auth", "token", "--user", OWNER)
    return {**os.environ, "GH_TOKEN": token}


def push_tag(tag: str, env: dict) -> None:
    helper = "!f() { echo username=" + OWNER + '; echo "password=$GH_TOKEN"; }; f'
    run(
        "git",
        "-c",
        "credential.helper=",
        "-c",
        f"credential.helper={helper}",
        "push",
        "--quiet",
        "origin",
        tag,
        env=env,
    )


def tag_and_push(version: str) -> str:
    """--publish (D178): the annotated tag on this commit, pushed as the owner; CI builds and publishes from it."""
    tag = tag_of(version)
    git("tag", "-a", tag, "-m", f"kept {version}")
    push_tag(tag, owner_env())
    return f"https://github.com/{updates.REPOSITORY}/actions"


def release(version: str, zip_path: Path, text: str, draft: bool, env: dict | None = None) -> str:
    """The GitHub release: a draft from here (to review), or, in CI, the published one for the tag pushed."""
    tag = tag_of(version)
    env = env if env is not None else owner_env()
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as notes:
        notes.write(text)
    try:
        args = [
            "gh",
            "release",
            "create",
            tag,
            str(zip_path),
            "--repo",
            updates.REPOSITORY,
            "--title",
            f"kept {version}",
            "--notes-file",
            notes.name,
        ]
        if draft:  # GitHub makes the tag when the draft is published, on this commit
            args += ["--draft", "--target", git("rev-parse", "HEAD")]
        else:
            args += ["--verify-tag"]
        args += ["--prerelease"] if is_prerelease(version) else ["--latest"]
        url = run(*args, env=env)
    finally:
        os.unlink(notes.name)
    body = run("gh", "release", "view", tag, "--repo", updates.REPOSITORY, "--json", "body", "--jq", ".body", env=env)
    if digest_of(text) not in body:  # what GitHub keeps must carry the zip's hash, as published
        raise Refused(f"the release at {url} lacks the zip's SHA-256 in its description: add it there by hand")
    return url


def ci_release(zip_path: Path, tag: str, commit: str) -> int:
    """In CI, for a pushed tag (D178): the tag is this version's, the zip this commit's, the notes written; then the
    release, with GitHub's token for this run (GH_TOKEN), the same title and description as from here."""
    version = build.version()
    if tag != tag_of(version):
        say(f"Not published: the tag {tag} is not this version's ({tag_of(version)}).")
        return 1
    if zip_path.name != zip_name(version, commit[:7]):
        say(f"Not published: {zip_path.name} is not {zip_name(version, commit[:7])}.")
        return 1
    try:
        notes = check_notes(version)
        url = release(
            version, zip_path, description(notes, zip_path.name, sha256(zip_path)), draft=False, env=dict(os.environ)
        )
    except Refused as e:
        say(f"Not published: {e}.")
        return 1
    say(f"Published: {url}")
    return 0


def main(argv: list[str]) -> int:
    if "--ci-release" in argv:
        return ci_release(
            Path(argv[argv.index("--ci-release") + 1]),
            os.environ.get("GITHUB_REF_NAME", ""),
            os.environ.get("GITHUB_SHA", ""),
        )
    draft, publish = "--draft" in argv, "--publish" in argv
    if draft and publish:
        say("--draft or --publish, not both")
        return 2
    version = build.version()
    try:
        commit = check_repository(version)
        check_version(version, latest_published())
        notes = check_notes(version)
        zip_path = make_zip(version, commit, rebuild="--no-build" not in argv)
    except (Refused, updates.CheckFailed) as e:
        say(f"Not published: {e}.")
        return 1
    digest = sha256(zip_path)
    text = description(notes, zip_path.name, digest)
    kind = "a pre-release" if is_prerelease(version) else "the latest release"
    say(
        f"kept {version} from {commit}: {zip_path.name} ({zip_path.stat().st_size / 1e6:.0f} MB), SHA-256 {digest}, "
        f"as {kind}."
    )
    if not (draft or publish):
        say("Checked and built; nothing sent. --draft makes a draft to review on GitHub; --publish publishes it.")
        return 0
    if publish:  # CI builds the tag's commit and publishes the release (D178)
        say(
            f"Tagged {tag_of(version)} and pushed: GitHub's CI builds it and publishes the release; follow it at "
            f"{tag_and_push(version)}"
        )
        return 0
    try:
        url = release(version, zip_path, text, draft=True)
    except Refused as e:
        say(f"Not published: {e}.")
        return 1
    say(f"Draft made: {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
