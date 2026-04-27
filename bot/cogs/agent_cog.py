from __future__ import annotations

import logging
import re

import discord
from discord.ext import commands

from core import permissions, task_manager
from core.notifier import Milestone, send_milestone

log = logging.getLogger(__name__)

_GITHUB_URL_RE = re.compile(
    r"https://github\.com/([\w\-\.]+)/([\w\-\.]+?)(?:\.git)?(?=[/\s?#]|$)"
)


class AgentCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return

        user_id = str(message.author.id)
        chan_id = str(message.channel.id)

        reply_text = re.sub(rf"<@!?{self.bot.user.id}>", "", message.content).strip()
        if task_manager.resolve_pending_reply(user_id, chan_id, reply_text):
            try:
                await message.add_reaction("✅")
            except Exception:
                pass
            return

        if self.bot.user not in message.mentions:
            return

        log.info("Message from %s in %s: %r", user_id, chan_id, message.content[:80])

        try:
            await self._handle(message, user_id, chan_id)
        except Exception as e:
            log.exception("Unhandled error in on_message for user %s", user_id)
            try:
                await message.reply(f"처리 중 오류가 발생했습니다: {e}", mention_author=False)
            except Exception:
                pass

    async def _handle(self, message: discord.Message, user_id: str, chan_id: str) -> None:
        text = re.sub(rf"<@!?{self.bot.user.id}>", "", message.content).strip()
        lower = text.lower()

        if lower in ("도움말", "help", "help!"):
            await message.channel.send(self._help_text())
            return
        if lower in ("작업 목록", "tasks", "list"):
            await self._show_tasks(message.channel)
            return
        if lower.startswith("작업 취소") or lower.startswith("cancel"):
            parts = text.split()
            if len(parts) >= 2:
                task_id = parts[-1]
                ok = task_manager.cancel_task(task_id)
                await message.channel.send(
                    f"Task `{task_id}` {'취소됐어요.' if ok else '를 찾을 수 없거나 이미 완료됐어요.'}"
                )
            return

        if lower.startswith("pr 닫기") or lower.startswith("close pr"):
            parts = text.split()
            pr_url = next((p for p in parts if "github.com" in p and "/pull/" in p), None)
            if not pr_url:
                await message.reply("닫을 PR URL을 포함해서 보내주세요. 예: `@봇 PR 닫기 https://github.com/owner/repo/pull/123`", mention_author=False)
                return
            try:
                from services.pr_creator import close_pr
                result = await close_pr(pr_url)
                await message.channel.send(result)
            except Exception as e:
                await message.channel.send(f"PR 닫기 실패: {e}")
            return

        url_match = _GITHUB_URL_RE.search(text)
        task_text = _GITHUB_URL_RE.sub("", text).strip(" :-")

        if url_match:
            if not permissions.can_use_dynamic_url(user_id, chan_id):
                log.info("Dynamic URL denied: user=%s chan=%s", user_id, chan_id)
                await message.reply(
                    "이 채널에서는 동적 URL을 사용할 권한이 없어요.",
                    mention_author=False,
                )
                return
            repo_url = f"https://github.com/{url_match.group(1)}/{url_match.group(2)}"
        else:
            repo_url = permissions.find_repo_for_channel(chan_id, user_id)
            if not repo_url:
                log.info("No repo found for chan=%s user=%s", chan_id, user_id)
                await message.reply(
                    "이 채널에 등록된 레포가 없거나 권한이 없어요. "
                    "GitHub URL을 직접 포함해서 보내주세요.",
                    mention_author=False,
                )
                return

        if not task_text:
            task_text = text

        log.info("Submitting task: repo=%s text=%r", repo_url, task_text[:60])

        task = await task_manager.submit(
            user_id=user_id,
            channel=message.channel,
            repo_url=repo_url,
            task_text=task_text,
        )
        await send_milestone(message.channel, task, Milestone.QUEUED)

    async def _show_tasks(self, channel: discord.TextChannel) -> None:
        tasks = task_manager.list_tasks()
        if not tasks:
            await channel.send("현재 실행 중이거나 대기 중인 작업이 없어요.")
            return
        lines = []
        for t in tasks[-10:]:
            lines.append(f"`{t.id[:8]}` | {t.status:10} | {t.repo_slug} | {t.task_text[:40]}")
        await channel.send("**최근 작업 목록:**\n" + "\n".join(lines))

    @staticmethod
    def _help_text() -> str:
        return (
            "**Discord AI Coding Agent**\n"
            "```\n"
            "@봇 <작업 설명> https://github.com/owner/repo\n"
            "@봇 <작업 설명>              (채널 기본 레포 사용)\n"
            "@봇 작업 목록\n"
            "@봇 작업 취소 <task-id>\n"
            "@봇 PR 닫기 <PR URL>\n"
            "```"
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AgentCog(bot))
