import asyncio
import logging
import sys
from pathlib import Path

import discord
from discord.ext import commands

sys.path.insert(0, str(Path(__file__).parent))

from core.config import config
from core import task_manager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("/logs/bot.log", encoding="utf-8"),
    ],
)
log = logging.getLogger(__name__)


async def main() -> None:
    intents = discord.Intents.default()
    intents.message_content = True
    intents.messages = True

    bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)

    @bot.event
    async def on_ready() -> None:
        log.info("Logged in as %s (id=%s)", bot.user, bot.user.id)
        asyncio.create_task(task_manager.cleanup_loop())

    @bot.event
    async def on_error(event: str, *args, **kwargs) -> None:
        log.exception("Unhandled error in %s", event)

    await bot.load_extension("cogs.agent_cog")

    async with bot:
        await bot.start(config.discord_token)


if __name__ == "__main__":
    asyncio.run(main())
