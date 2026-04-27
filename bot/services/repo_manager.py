from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from urllib.parse import urlparse

import git

from core.config import config

log = logging.getLogger(__name__)

_GITHUB_RE = re.compile(r"github\.com[:/]([\w\-\.]+)/([\w\-\.]+?)(?:\.git)?$")


def parse_github_url(url: str) -> tuple[str, str]:
    """Return (owner, repo) from a GitHub URL, raises ValueError if invalid."""
    url = url.rstrip("/")
    m = _GITHUB_RE.search(url)
    if not m:
        raise ValueError(f"Not a valid GitHub URL: {url}")
    return m.group(1), m.group(2)


def _auth_url(url: str, token: str) -> str:
    parsed = urlparse(url)
    return parsed._replace(netloc=f"{token}@{parsed.netloc}").geturl()


def repo_dir(repo_url: str) -> Path:
    owner, repo = parse_github_url(repo_url)
    return config.codebases_path / owner / repo


def _get_default_branch(repo: git.Repo) -> str:
    try:
        return repo.remotes.origin.refs["HEAD"].reference.remote_head
    except (IndexError, AttributeError):
        for name in ("main", "master"):
            if name in [r.remote_head for r in repo.remotes.origin.refs]:
                return name
        return "main"


async def clone_or_update(repo_url: str) -> Path:
    """Clone the repo if missing, otherwise fetch + pull. Returns the local path."""
    target = repo_dir(repo_url)
    auth_url = _auth_url(repo_url, config.github_token)
    loop = asyncio.get_running_loop()

    def _sync():
        if target.exists() and (target / ".git").exists():
            log.info("Updating existing repo at %s", target)
            repo = git.Repo(target)
            origin = repo.remotes.origin
            origin.set_url(auth_url)
            origin.fetch()
            default = _get_default_branch(repo)
            repo.git.checkout(default)
            origin.pull()
        else:
            log.info("Cloning %s → %s", repo_url, target)
            target.mkdir(parents=True, exist_ok=True)
            git.Repo.clone_from(auth_url, target, env={"GIT_TERMINAL_PROMPT": "0"})
        return target

    return await loop.run_in_executor(None, _sync)


async def checkout_branch(repo_path: Path, branch: str) -> str:
    loop = asyncio.get_running_loop()

    def _sync():
        repo = git.Repo(repo_path)
        repo.remotes.origin.fetch()
        local_branches = [b.name for b in repo.branches]
        if branch in local_branches:
            repo.git.checkout(branch)
            repo.remotes.origin.pull()
        else:
            remote_refs = [r.remote_head for r in repo.remotes.origin.refs]
            if branch in remote_refs:
                repo.git.checkout("-b", branch, f"origin/{branch}")
            else:
                log.warning("Branch '%s' not found locally or remotely, staying on current branch", branch)
                return repo.active_branch.name
        return branch

    return await loop.run_in_executor(None, _sync)


async def delete_branch(repo_path: Path, branch: str, *, remote: bool = False) -> None:
    loop = asyncio.get_running_loop()

    def _sync():
        try:
            repo = git.Repo(repo_path)
            default = _get_default_branch(repo)
            if repo.active_branch.name == branch:
                repo.git.checkout(default)
            if branch in [b.name for b in repo.branches]:
                repo.git.branch("-D", branch)
                log.info("Deleted local branch: %s", branch)
            if remote:
                try:
                    repo.git.push("origin", "--delete", branch)
                    log.info("Deleted remote branch: %s", branch)
                except git.GitCommandError as e:
                    log.warning("Remote branch delete failed (may already be gone): %s", e)
        except Exception as e:
            log.warning("Branch cleanup failed for %s: %s", branch, e)

    await loop.run_in_executor(None, _sync)


async def prepare_branch(repo_path: Path, branch_name: str) -> str:
    """Create (or reset) the working branch. Returns the actual branch name used."""
    loop = asyncio.get_running_loop()

    def _sync():
        repo = git.Repo(repo_path)
        default = _get_default_branch(repo)

        # Avoid collision with existing remote branches
        candidate = branch_name
        existing = {r.remote_head for r in repo.remotes.origin.refs}
        suffix = 1
        while candidate in existing:
            candidate = f"{branch_name}-v{suffix}"
            suffix += 1

        if candidate in [b.name for b in repo.branches]:
            repo.git.checkout(candidate)
            repo.git.reset("--hard", f"origin/{default}")
        else:
            repo.git.checkout("-b", candidate, f"origin/{default}")

        return candidate

    return await loop.run_in_executor(None, _sync)
