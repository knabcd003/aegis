"""Keep private work out of the public repo.

    python -m aegis_sdk.publish LIBRARY id@version    # copy one public version into this repo's library
    git config core.hooksPath .githooks               # once per clone: check every push

Every item version is private unless its Manifest says ``visibility="public"``. Publishing one never
affects other versions. The push check reads every new commit, not just the latest files, because
older versions stay readable in the history.

``.aegis-private`` (never committed) lists words that may not be pushed, one per line. A line
``library: PATH`` also protects the names of all private items in that library.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional

from aegis_sdk.library import LibraryError
from aegis_sdk.store import _VERSION_FILE, DEFAULT_ROOT, REPO_ROOT, build_catalog, item_files, load_library

TERMS_FILE = ".aegis-private"
BLOCKED_FILES = (".env", "*.pem", "*.sealed", "*.parquet", "*.db", "*.pkl", "studies/*", "runs/*", "vault/*", "data/*", "*/ledger.jsonl", TERMS_FILE)
SECRETS = {
    "a private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "an API key": r"\b(gsk_[A-Za-z0-9]{20,}|nvapi-[\w-]{20,}|sk-(ant|or|proj)-[\w-]{16,}|AIza[\w-]{30,}|csk-[a-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|AKIA[A-Z0-9]{16})",
}


def visibility(source: str) -> str:
    """The label in an item file, read without running it."""
    for n in ast.walk(ast.parse(source)):
        if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "Manifest":
            for k in n.keywords:
                if k.arg == "visibility" and isinstance(k.value, ast.Constant):
                    return k.value.value
    return "private"


class Scanner:
    """Finds private content in text. Messages never repeat a secret."""

    def __init__(self, repo: Path = REPO_ROOT):
        self.terms: list[str] = []
        libraries = []
        if (repo / TERMS_FILE).exists():
            for line in map(str.strip, (repo / TERMS_FILE).read_text().splitlines()):
                if line.startswith("library:"):
                    libraries.append((repo / line.removeprefix("library:").strip()).resolve())
                elif line and not line.startswith("#"):
                    self.terms.append(line)
        for root in libraries:
            if not root.is_dir():
                raise LibraryError(f"{TERMS_FILE} names the library {root}, which does not exist")
            files = item_files(root)
            public = {p.parent.name for p in files if visibility(p.read_text()) == "public"}
            self.terms += sorted({p.parent.name for p in files} - public)
        self.values = []
        if (repo / ".env").exists():
            pairs = [line.split("=", 1) for line in (repo / ".env").read_text().splitlines() if "=" in line and not line.lstrip().startswith("#")]
            self.values = [(k.strip(), v) for k, raw in pairs if len(v := raw.strip().strip("\"'")) >= 12]

    def problems(self, text: str) -> list[str]:
        out = [f"contains the value of {k} from .env" for k, v in self.values if v in text]
        out += [f"looks like it contains {what}" for what, rx in SECRETS.items() if re.search(rx, text)]
        if str(Path.home()) in text:
            out.append("contains your home folder's path")
        return out + [f"mentions '{t}', which is private" for t in self.terms if re.search(rf"(?<![a-z0-9_]){re.escape(t)}(?![a-z0-9_])", text, re.I)]


# ---------------------------------------------------------------- publishing one version

def check_item(root: Path | str, key: str, scanner: Optional[Scanner] = None) -> tuple[Path, list[str]]:
    """The item's file, and every reason it cannot be published."""
    root = Path(root)
    id_, _, version = key.partition("@")
    path = root / id_ / f"v{version.replace('.', '_')}.py"
    if not _VERSION_FILE.match(path.name) or not path.exists():
        raise LibraryError(f"no item {key} in {root}")
    text = path.read_text()
    problems = (scanner or Scanner()).problems(text)
    if visibility(text) != "public":
        problems.append('is private; set visibility="public" in its Manifest first')
    if re.search(r"\b__file__\b", text):
        problems.append("reads files stored next to it, which other people will not have")
    if (DEFAULT_ROOT / id_ / path.name).exists():
        problems.append("is already published; a change needs a new version")
    if not problems:
        load_library([root], verify=True).get(key)
    return path, problems


def publish(root: Path | str, key: str, target: Path = DEFAULT_ROOT) -> Path:
    path, problems = check_item(root, key)
    if problems:
        raise LibraryError(f"{key} cannot be published:\n" + "\n".join(f"- it {p}" for p in problems))
    out = target / path.parent.name / path.name
    new_folder = not out.parent.exists()
    out.parent.mkdir(exist_ok=True)
    (out.parent / "__init__.py").touch()
    shutil.copyfile(path, out)
    _, reports = build_catalog(target)
    if failed := [str(r) for r in reports.values() if not r.passed]:
        shutil.rmtree(out.parent) if new_folder else out.unlink()
        raise LibraryError(f"{key} fails in the public library, so it was taken out again:\n" + "\n".join(failed))
    return out


# ---------------------------------------------------------------- checking a push

def _git(*args: str, repo: Path = REPO_ROOT) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, encoding="utf-8", errors="replace").stdout


def _exists(repo: Path, ref: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", ref], cwd=repo, capture_output=True).returncode == 0


def check_commit(sha: str, scanner: Scanner, repo: Path = REPO_ROOT) -> list[str]:
    out = [f"commit message {p}" for p in scanner.problems(_git("log", "-1", "--format=%B", sha, repo=repo))]
    base = ["diff-tree", "--root", "-r", "-m", "--no-commit-id", "--no-renames"]
    files = sorted(set(_git(*base, "--name-only", "--diff-filter=AM", "-z", sha, repo=repo).split("\0")) - {""})
    for f in files:
        if any(fnmatch.fnmatch(f, b) or fnmatch.fnmatch(Path(f).name, b) for b in BLOCKED_FILES):
            out.append(f"{f}: this kind of file stays private")
            continue
        diff = _git(*base, "-p", "-U0", sha, "--", f":(literal){f}", repo=repo)
        added = "\n".join(line[1:] for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++ "))
        out += [f"{f}: {p}" for p in scanner.problems(f + "\n" + added)]
        parts = Path(f).parts
        if parts[0] == "library" and _VERSION_FILE.match(parts[-1]) and visibility(_git("show", f"{sha}:{f}", repo=repo)) != "public":
            out.append(f"{f}: this item version is private")
        if parts[0] == "systems" and f.endswith(".json"):
            for node in json.loads(_git("show", f"{sha}:{f}", repo=repo)).get("nodes", {}).values():
                id_, _, v = node["item"].partition("@")
                if not _exists(repo, f"{sha}:library/{id_}/v{v.replace('.', '_')}.py"):
                    out.append(f"{f}: uses {node['item']}, which is not in the public library")
    return out


def check_push(refs: Iterable[str], remote: str, repo: Path = REPO_ROOT) -> list[str]:
    """``refs`` are the lines git gives a pre-push hook. Returns every problem in the new commits."""
    scanner, commits, out = Scanner(repo), {}, []
    for line in refs:
        name, sha, _, _ = line.split()
        if set(sha) == {"0"}:
            continue  # deleting a branch publishes nothing
        out += [f"branch name {p}" for p in scanner.problems(name)]
        commits |= dict.fromkeys(_git("rev-list", "--reverse", sha, "--not", f"--remotes={remote}", repo=repo).split())
    for sha in commits:
        out += [f"{sha[:8]} {p}" for p in check_commit(sha, scanner, repo)]
    return out


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("library", nargs="?")
    a.add_argument("item", nargs="?", help="id@version")
    a.add_argument("--pre-push", metavar="REMOTE", help="used by .githooks/pre-push")
    args = a.parse_args()
    if args.pre_push:
        if problems := check_push(sys.stdin, args.pre_push):
            raise SystemExit("Push stopped, nothing was sent:\n" + "\n".join(f"- {p}" for p in problems))
        return
    if not (args.library and args.item):
        a.error("give a library folder and an item, such as ../my-library my_item@1.0.0")
    try:
        path, problems = check_item(args.library, args.item)
        if not problems:
            print(path.read_text())
            if input(f"Anyone will be able to read the code above. Type {args.item} to publish it: ").strip() != args.item:
                raise SystemExit("not published")
        print(f"added {publish(args.library, args.item)}\nIt becomes public when you commit and push it.")
    except LibraryError as e:
        raise SystemExit(f"error: {e.args[0]}")


if __name__ == "__main__":
    main()
