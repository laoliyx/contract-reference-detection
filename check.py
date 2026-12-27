"""Finish-line check for this repository. Run it before calling a task done.

Exit code 0 means every hard check passed. Warnings never fail the run; they
list cleanup that is safe to do. Hard checks: clean working tree, pre-commit
hook installed, ruff lint and format clean over the whole tree, no file over
500 KB, no secret-looking name or key-like string, complete prompt profiles.

Usage:  python check.py [--skip-hook]    --skip-hook is for CI, which never commits
"""

import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STALE_DAYS = 7
PROFILE_DIR = ROOT / "src" / "contract_reference_detection" / "detection" / "prompts"
PROFILE_FILES = ("prompt.md", "profile.json", "README.md")
MAX_FILE_KB = 500
SECRET_NAME = re.compile(
    r"(^|/)("
    r"\.env(\..*)?|\.envrc|[^/]*\.env|"
    r"id_(rsa|dsa|ecdsa|ed25519)|"
    r"[^/]*\.(pem|key|p12|pfx|ppk|jks)|"
    r"(credentials|secrets)\.[^/]+"
    r")$",
    re.I,
)
SECRET_TEXT = re.compile(
    r"(sk-(proj-|ant-)?[A-Za-z0-9_-]{20,}|gh[porsu]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
    r"|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|glpat-[A-Za-z0-9_-]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"
)


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a command in the repository root and return the completed process.

    Output is captured and decoded as UTF-8 so git and ruff messages survive
    whatever code page the console uses.
    """
    return subprocess.run(
        cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def run_git(*args: str) -> str:
    """Run a git command and return its stdout.

    Exits with git's own stderr text when the command fails, so the user sees
    the real git message instead of a Python traceback.
    """
    result = run(["git", *args])
    if result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout


def is_merged(branch: str) -> bool:
    """Return True when every commit of `branch` is already contained in main.

    Calls git merge-base directly: a non-zero exit is a normal answer here
    ("not merged"), not an error worth stopping for.
    """
    return run(["git", "merge-base", "--is-ancestor", branch, "main"]).returncode == 0


def check_tree() -> list[str]:
    """Return one failure line for each uncommitted or untracked file."""
    return [
        f"uncommitted: {line.strip()}" for line in run_git("status", "--porcelain").splitlines()
    ]


def check_hook() -> list[str]:
    """Return a failure line when the pre-commit hook is not installed.

    Hooks live in the common git directory, which all worktrees share, so this
    also works when the check runs from inside a worktree. Skipped with
    --skip-hook, which CI uses because it never commits.
    """
    if "--skip-hook" in sys.argv:
        return []
    hooks_dir = Path(run_git("rev-parse", "--git-common-dir").strip()) / "hooks"
    if not hooks_dir.is_absolute():
        hooks_dir = ROOT / hooks_dir
    hook = hooks_dir / "pre-commit"
    if hook.is_file() and "pre_commit" in hook.read_text(encoding="utf-8"):
        return []
    return [f"pre-commit hook missing; install it: {sys.executable} -m pre_commit install"]


def check_ruff() -> list[str]:
    """Run ruff lint and format over the whole tree and return failure lines.

    This is what catches changes that slipped in with `git commit --no-verify`.
    ruff is started through `sys.executable -m ruff` so the venv's ruff is used
    without the .exe launcher, which application-control policies may block.
    """
    problems = []
    for args in (("check", "."), ("format", "--check", ".")):
        result = run([sys.executable, "-m", "ruff", *args])
        if "No module named" in result.stderr:
            return [f"ruff is not installed; install it: {sys.executable} -m pip install -e .[dev]"]
        if result.returncode != 0:
            problems.append(f"ruff {' '.join(args)}:\n{result.stdout.strip()}")
    return problems


def check_large_files() -> list[str]:
    """Return a failure line for every tracked or staged file above MAX_FILE_KB.

    Datasets, model weights and environments stay outside Git; this catches them
    before a pull request can merge, since CI runs this check.
    """
    oversized = []
    for name in filter(None, run_git("ls-files", "-z").split("\0")):
        path = ROOT / name
        if path.is_file() and path.stat().st_size > MAX_FILE_KB * 1024:
            oversized.append(f"{name} ({path.stat().st_size // 1024} KB, limit {MAX_FILE_KB} KB)")
    return oversized


def check_branches() -> list[str]:
    """Return a warning for each local branch that is merged or stale.

    A merged branch carries nothing new and can be deleted. An unmerged branch
    older than STALE_DAYS needs a decision: merge it, or delete it.
    """
    warnings = []
    fmt = "--format=%(refname:short)|%(committerdate:unix)"
    for line in run_git("for-each-ref", fmt, "refs/heads").splitlines():
        name, stamp = line.split("|")
        if name == "main":
            continue
        if is_merged(name):
            warnings.append(f"branch '{name}' is merged into main; delete: git branch -d {name}")
        elif time.time() - int(stamp) > STALE_DAYS * 86400:
            warnings.append(
                f"branch '{name}' is unmerged and older than {STALE_DAYS} days; merge or delete"
            )
    return warnings


def check_worktrees() -> list[str]:
    """Return a warning for each worktree that is merged or whose folder is gone.

    Worktrees are temporary. One whose branch is already in main holds nothing
    new and can be removed. One whose folder vanished only needs pruning.
    """
    warnings = []
    current = ""
    for line in run_git("worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            current = line[len("worktree ") :]
        elif line.startswith("branch refs/heads/"):
            name = line[len("branch refs/heads/") :]
            if Path(current) != ROOT and is_merged(name):
                cmd = f'git worktree remove "{current}"'
                warnings.append(f"worktree '{current}' holds merged branch '{name}'; remove: {cmd}")
        elif line.startswith("prunable"):
            warnings.append(f"worktree '{current}' has no folder; prune: git worktree prune")
    return warnings


def check_profiles_present() -> list[str]:
    """Warn while no prompts directory is packaged; frozen profiles arrive with step 11."""
    if not PROFILE_DIR.is_dir():
        return ["no packaged prompt profiles yet (frozen profiles arrive with step 11)"]
    return []


def check_profiles() -> list[str]:
    """Return a failure line for each packaged profile that lacks a required file.

    A frozen prompt is only reproducible when its words, its manifest and its
    change note travel together. Nothing is checked before the prompts
    directory exists; an existing directory with no profile fails.
    """
    if not PROFILE_DIR.is_dir():
        return []
    profiles = sorted(p for p in PROFILE_DIR.iterdir() if p.is_dir())
    if not profiles:
        return ["prompts directory holds no profile"]
    failures = []
    for profile in profiles:
        missing = [name for name in PROFILE_FILES if not (profile / name).is_file()]
        if missing:
            failures.append(f"profile '{profile.name}' is missing: {', '.join(missing)}")
    return failures


def check_secrets() -> list[str]:
    """Return a failure line for every tracked file with a secret-looking name or content.

    Names fail when they are an environment file (`.env`, `.envrc`, `*.env`),
    a private key file (`id_rsa`, `id_ed25519`, `*.pem`, `*.key`, `*.p12`,
    `*.pfx`, `*.ppk`, `*.jks`) or `credentials.*`/`secrets.*`. Text fails when it
    holds a recognised key format or a JWT; this is a baseline, not a proof.
    Files over 2 MB are not read.
    """
    findings = []
    for name in filter(None, run_git("ls-files", "-z").split("\0")):
        if SECRET_NAME.search(name):
            findings.append(f"{name}: name looks like a secret file")
            continue
        path = ROOT / name
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if SECRET_TEXT.search(text):
            findings.append(f"{name}: contains a key-like string")
    return findings


def main() -> int:
    """Run every check, print one line per finding, and return the exit code.

    FAIL lines must be fixed before a task is called done. WARN lines are
    cleanup suggestions and never fail the run.
    """
    hard = [
        ("working tree", check_tree),
        ("pre-commit hook", check_hook),
        ("ruff", check_ruff),
        ("large files", check_large_files),
        ("secrets", check_secrets),
        ("prompt profiles", check_profiles),
    ]
    soft = [
        ("branches", check_branches),
        ("worktrees", check_worktrees),
        ("packaged profiles", check_profiles_present),
    ]
    failures = 0
    for name, check in hard:
        lines = check()
        failures += len(lines)
        print("\n".join(f"FAIL [{name}] {line}" for line in lines) or f"ok   [{name}]")
    for name, check in soft:
        lines = check()
        print("\n".join(f"WARN [{name}] {line}" for line in lines) or f"ok   [{name}]")
    verdict = "PASS" if failures == 0 else "FAIL"
    print(f"\n{verdict}: {failures} problem(s) must be fixed before finishing.")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
