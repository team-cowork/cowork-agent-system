from __future__ import annotations

import logging
from pathlib import Path

from github import Github, GithubException

from core.config import config
from services.repo_manager import parse_github_url, _get_default_branch
import git

log = logging.getLogger(__name__)

_gh = Github(config.github_token)


def _resolve_base_branch(local_repo: git.Repo, gh_repo, preferred: str | None) -> str:
    if preferred:
        return preferred
    remote_branches = {ref.name.removeprefix("origin/") for ref in local_repo.remotes.origin.refs}
    for candidate in ("develop", "main", "master"):
        if candidate in remote_branches:
            return candidate
    return _get_default_branch(local_repo)


async def create_pr(
    repo_url: str,
    branch_name: str,
    task_text: str,
    task_id: str,
    repo_path: Path,
    pr_title: str = "",
    pr_body: str = "",
    base_branch: str | None = None,
    labels: list[str] | None = None,
) -> str:
    """Open a PR with AI-generated or fallback title/body. Returns the PR HTML URL."""
    import asyncio
    loop = asyncio.get_running_loop()

    def _sync():
        owner, repo_name = parse_github_url(repo_url)
        local_repo = git.Repo(repo_path)

        try:
            local_repo.remotes.origin.push(branch_name)
        except git.GitCommandError as e:
            log.warning("Push warning (may already be up-to-date): %s", e)

        gh_repo = _gh.get_repo(f"{owner}/{repo_name}")
        base = _resolve_base_branch(local_repo, gh_repo, base_branch)

        title = pr_title or f"[AI] {task_text[:60].replace(chr(10), ' ').strip()}"
        body = pr_body or (
            f"## 개요\n\n{task_text}\n\n"
            f"---\n*Task ID: `{task_id}`  |  Discord AI Coding Agent 자동 생성*"
        )

        try:
            pr = gh_repo.create_pull(
                title=title,
                body=body,
                head=branch_name,
                base=base,
            )
            if labels:
                try:
                    pr.add_to_labels(*labels)
                except GithubException as e:
                    log.warning("Label apply failed (non-fatal): %s", e)
            return pr.html_url
        except GithubException as e:
            raise RuntimeError(f"PR 생성 실패: {e.data.get('message', str(e))}")

    return await loop.run_in_executor(None, _sync)


async def close_pr(pr_url: str) -> str:
    """Close a GitHub PR by URL. Returns a status message."""
    import asyncio
    loop = asyncio.get_running_loop()

    def _sync():
        import re
        m = re.match(r"https://github\.com/([\w\-\.]+)/([\w\-\.]+)/pull/(\d+)", pr_url)
        if not m:
            raise ValueError(f"유효하지 않은 PR URL: {pr_url}")
        owner, repo_name, pr_number = m.group(1), m.group(2), int(m.group(3))
        gh_repo = _gh.get_repo(f"{owner}/{repo_name}")
        pr = gh_repo.get_pull(pr_number)
        if pr.state == "closed":
            return f"PR #{pr_number}은 이미 닫혀 있습니다."
        pr.edit(state="closed")
        return f"PR #{pr_number} 닫기 완료: {pr_url}"

    return await loop.run_in_executor(None, _sync)
