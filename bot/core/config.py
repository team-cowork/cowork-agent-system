from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml
from dotenv import load_dotenv

load_dotenv()


@dataclass
class LLMConfig:
    name: str
    model: str
    api_key: str
    base_url: str


@dataclass
class RepoEntry:
    id: str
    url: str
    default_branch: str
    description: str
    allowed_channels: list[str]
    allowed_users: list[str]


class Config:
    _instance: Optional["Config"] = None

    def __new__(cls) -> "Config":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._load()
        return cls._instance

    def _load(self) -> None:
        repos_file = Path(__file__).parent.parent / "config" / "repos.yml"
        raw = yaml.safe_load(repos_file.read_text())

        self.repos: dict[str, RepoEntry] = {
            r["id"]: RepoEntry(
                id=r["id"],
                url=r["url"],
                default_branch=r.get("default_branch", "main"),
                description=r.get("description", ""),
                allowed_channels=[str(c) for c in r.get("allowed_channels", [])],
                allowed_users=[str(u) for u in r.get("allowed_users", [])],
            )
            for r in raw.get("repos", [])
        }

        self.dynamic_url_channels: set[str] = {
            str(c) for c in raw.get("dynamic_url_channels", [])
        }
        self.dynamic_url_users: set[str] = {
            str(u) for u in raw.get("dynamic_url_users", [])
        }

        self.llm_chain: list[LLMConfig] = []
        for name, env_key, env_base, env_model, default_base in [
            ("groq",     "GROQ_API_KEY",     None,
             "GROQ_MODEL", "https://api.groq.com/openai/v1"),
            ("deepseek", "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL",
             "DEEPSEEK_MODEL", "https://api.deepseek.com"),
            ("glm",      "GLM_API_KEY",      "GLM_BASE_URL",
             "GLM_MODEL", "https://open.bigmodel.cn/api/paas/v4/"),
        ]:
            api_key = os.environ.get(env_key, "")
            if not api_key:
                continue
            self.llm_chain.append(LLMConfig(
                name=name,
                model=os.environ.get(env_model, ""),
                api_key=api_key,
                base_url=(os.environ.get(env_base) if env_base else None) or default_base,
            ))

        self.discord_token: str = os.environ["DISCORD_BOT_TOKEN"]
        self.github_token: str = os.environ["GITHUB_TOKEN"]
        self.codebases_path: Path = Path(os.environ.get("CODEBASES_PATH", "/codebases"))
        self.logs_path: Path = Path(os.environ.get("LOGS_PATH", "/logs"))
        self.max_concurrent_tasks: int = 2
        self.task_timeout_seconds: int = 1800  # 30 min


config = Config()
