from __future__ import annotations

import discord
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.task_manager import TaskRecord


class Milestone(str, Enum):
    QUEUED        = "queued"
    STARTED       = "started"
    ANALYSIS_DONE = "analysis_done"
    CODE_CHANGED  = "code_changed"
    PR_CREATED    = "pr_created"
    RESULT        = "result"
    ERROR         = "error"


_COLORS = {
    Milestone.QUEUED:        0x95A5A6,
    Milestone.STARTED:       0x3498DB,
    Milestone.ANALYSIS_DONE: 0xF39C12,
    Milestone.CODE_CHANGED:  0x9B59B6,
    Milestone.PR_CREATED:    0x2ECC71,
    Milestone.RESULT:        0x1ABC9C,
    Milestone.ERROR:         0xE74C3C,
}

_TITLES = {
    Milestone.QUEUED:        "작업 대기 중",
    Milestone.STARTED:       "작업 시작",
    Milestone.ANALYSIS_DONE: "분석 중",
    Milestone.CODE_CHANGED:  "코드 수정 완료",
    Milestone.PR_CREATED:    "PR 생성 완료",
    Milestone.RESULT:        "분석 결과",
    Milestone.ERROR:         "오류 발생",
}


async def send_text(channel: discord.TextChannel, message: str) -> discord.Message:
    return await channel.send(message)


async def send_milestone(
    channel: discord.TextChannel,
    task: "TaskRecord",
    milestone: Milestone,
    *,
    detail: str = "",
    pr_url: str = "",
) -> discord.Message:
    title = _TITLES[milestone]

    lines = [f"**레포:** `{task.repo_slug}`"]
    if task.task_text:
        lines.append(f"**작업:** {task.task_text[:200]}")
    if detail:
        lines.append(f"\n{detail}")

    embed = discord.Embed(
        title=title,
        description="\n".join(lines),
        color=_COLORS[milestone],
        timestamp=datetime.now(timezone.utc),
    )

    if pr_url:
        embed.add_field(name="Pull Request", value=f"[PR 보기]({pr_url})", inline=False)

    embed.set_footer(text=f"Task {task.id[:8]}")

    return await channel.send(embed=embed)
