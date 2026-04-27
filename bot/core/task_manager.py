from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

import discord

from core.config import config
from core.notifier import Milestone, send_milestone, send_text
from services import agent_runner, repo_manager
from services.repo_manager import parse_github_url

log = logging.getLogger(__name__)

_LOCAL_BRANCH_TTL  = timedelta(hours=24)
_REMOTE_BRANCH_TTL = timedelta(days=7)


@dataclass
class TaskRecord:
    id: str
    user_id: str
    channel: discord.TextChannel
    repo_url: str
    task_text: str
    repo_slug: str = ""
    status: str = "queued"
    branch: str = ""
    done_at: Optional[datetime] = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


_tasks: dict[str, TaskRecord] = {}
_semaphore: Optional[asyncio.Semaphore] = None
_repo_locks: dict[str, asyncio.Lock] = {}

_pending_replies: dict[str, asyncio.Future] = {}


def _get_semaphore() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(config.max_concurrent_tasks)
    return _semaphore


def _repo_lock(repo_url: str) -> asyncio.Lock:
    if repo_url not in _repo_locks:
        _repo_locks[repo_url] = asyncio.Lock()
    return _repo_locks[repo_url]


def list_tasks() -> list[TaskRecord]:
    return list(_tasks.values())


def cancel_task(task_id: str) -> bool:
    task = _tasks.get(task_id)
    if task and task.status in ("queued", "running"):
        task.status = "cancelled"
        return True
    return False


def resolve_pending_reply(user_id: str, channel_id: str, text: str) -> bool:
    key = f"{channel_id}:{user_id}"
    future = _pending_replies.get(key)
    if not future or future.done():
        return False
    future.set_result(text)
    return True


async def submit(
    user_id: str,
    channel: discord.TextChannel,
    repo_url: str,
    task_text: str,
) -> TaskRecord:
    owner, repo_name = parse_github_url(repo_url)
    task = TaskRecord(
        id=str(uuid.uuid4()),
        user_id=user_id,
        channel=channel,
        repo_url=repo_url,
        task_text=task_text,
        repo_slug=f"{owner}/{repo_name}",
    )
    _tasks[task.id] = task
    asyncio.create_task(_run(task))
    return task


async def _run(task: TaskRecord) -> None:
    sem = _get_semaphore()
    lock = _repo_lock(task.repo_url)

    async with sem:
        if task.status == "cancelled":
            return

        task.status = "running"

        try:
            async with lock:
                repo_path = await repo_manager.clone_or_update(task.repo_url)

            await send_milestone(task.channel, task, Milestone.STARTED)

            pr_created = False
            analysis_sent = False
            code_changed_sent = False

            async def on_analysis():
                nonlocal analysis_sent
                if not analysis_sent:
                    analysis_sent = True
                    await send_milestone(task.channel, task, Milestone.ANALYSIS_DONE)

            async def on_code_changed():
                nonlocal code_changed_sent
                if not code_changed_sent:
                    code_changed_sent = True
                    await send_milestone(task.channel, task, Milestone.CODE_CHANGED)

            async def on_pr_created(pr_url: str, branch_name: str):
                nonlocal pr_created
                pr_created = True
                task.branch = branch_name
                await send_milestone(task.channel, task, Milestone.PR_CREATED, pr_url=pr_url)

            async def on_message_sent(message: str):
                await send_text(task.channel, message)

            async def on_ask_user(question: str) -> str:
                key = f"{task.channel.id}:{task.user_id}"
                loop = asyncio.get_event_loop()
                future: asyncio.Future = loop.create_future()
                _pending_replies[key] = future
                try:
                    await send_text(
                        task.channel,
                        f"<@{task.user_id}> [Task `{task.id[:8]}`] {question}",
                    )
                    return await asyncio.wait_for(asyncio.shield(future), timeout=300)
                except asyncio.TimeoutError:
                    return "(응답 없음 — 작업을 계속 진행합니다)"
                finally:
                    _pending_replies.pop(key, None)

            result = await agent_runner.run(
                task_text=task.task_text,
                task_id=task.id,
                workspace=repo_path,
                repo_url=task.repo_url,
                on_analysis_done=on_analysis,
                on_code_changed=on_code_changed,
                on_pr_created=on_pr_created,
                on_message_sent=on_message_sent,
                on_ask_user=on_ask_user,
            )

            task.status = "done"
            task.done_at = datetime.now(timezone.utc)

            if not pr_created:
                summary = result.get("summary", "")
                await send_milestone(task.channel, task, Milestone.RESULT,
                                     detail=summary[:1800])

        except Exception as e:
            task.status = "failed"
            task.done_at = datetime.now(timezone.utc)
            log.exception("Task %s failed", task.id)
            await send_milestone(task.channel, task, Milestone.ERROR,
                                  detail=str(e)[:400])


async def cleanup_loop() -> None:
    while True:
        await asyncio.sleep(1800)
        await _run_cleanup()


async def _run_cleanup() -> None:
    now = datetime.now(timezone.utc)
    for task in list(_tasks.values()):
        if task.status not in ("done", "failed") or not task.branch or not task.done_at:
            continue

        repo_path = repo_manager.repo_dir(task.repo_url)
        if not repo_path.exists():
            continue

        age = now - task.done_at

        if age >= _REMOTE_BRANCH_TTL:
            log.info("Cleanup: deleting remote+local branch %s (task %s)", task.branch, task.id[:8])
            await repo_manager.delete_branch(repo_path, task.branch, remote=True)
            task.branch = ""

        elif age >= _LOCAL_BRANCH_TTL:
            log.info("Cleanup: deleting local branch %s (task %s)", task.branch, task.id[:8])
            await repo_manager.delete_branch(repo_path, task.branch, remote=False)
