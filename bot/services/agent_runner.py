from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
from typing import Callable, Awaitable, Optional

from openai import AsyncOpenAI

from core.config import config

log = logging.getLogger(__name__)


def _load_repo_conventions(workspace: Path) -> str:
    seen: set[str] = set()
    sections: list[str] = []

    def add(label: str, path: Path, max_chars: int = 5000) -> None:
        if not path.is_file():
            return
        content = path.read_text(errors="replace")[:max_chars].strip()
        if not content:
            return
        h = hashlib.md5(content.encode()).hexdigest()
        if h in seen:
            return
        seen.add(h)
        sections.append(f"### {label}\n{content}")

    for base in (".claude", ".agents"):
        skills_dir = workspace / base / "skills"
        if not skills_dir.is_dir():
            continue
        for skill in ("commit", "write-pr"):
            add(f"{base}/skills/{skill}/SKILL.md", skills_dir / skill / "SKILL.md")
            refs = skills_dir / skill / "references"
            if refs.is_dir():
                for ref in sorted(refs.glob("*.md")):
                    add(f"{base}/skills/{skill}/references/{ref.name}", ref, max_chars=2000)

    for pt in (".github/PULL_REQUEST_TEMPLATE.md", ".github/pull_request_template.md"):
        add(pt, workspace / pt, max_chars=2000)

    for rf in ("CLAUDE.md", "AGENTS.md"):
        add(rf, workspace / rf, max_chars=3000)

    return "\n\n".join(sections)


_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": (
                "Run a single shell command in the workspace and return its output. "
                "Inspect the result before deciding the next action. "
                "Execute one command at a time — do not chain with &&."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The shell command to run"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in a directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path relative to workspace root (default: '.')"},
                    "recursive": {"type": "boolean", "description": "Include subdirectories"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the contents of a file. Call multiple times to read multiple files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path relative to workspace root"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": (
                "Create or overwrite a file. "
                "Use only when actually changing source code or config files. "
                "Never use for analysis, lookup, or reporting tasks. "
                "Calling this tool commits you to completing the full git workflow and creating a PR."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path relative to workspace root"},
                    "content": {"type": "string", "description": "Full content to write"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_message",
            "description": (
                "Send a plain-text message to the Discord channel immediately. "
                "Use only for genuinely noteworthy updates: important findings, unexpected structure, "
                "direction changes, or commit/push completion. "
                "Do not send after every file read or command execution."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {"type": "string", "description": "Message to send"},
                },
                "required": ["message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_user",
            "description": (
                "Send a question to the user and wait for their reply. "
                "Use when the task direction is unclear or confirmation is needed. "
                "After receiving the answer, continue working — do not stop."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The question to ask"},
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_pr",
            "description": (
                "Open a GitHub Pull Request. "
                "Precondition: write_file must have been called and git add → commit → push must be complete. "
                "The system will block this call if the precondition is not met. "
                "Never call this for analysis, inspection, or listing tasks."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "PR title (follow repo conventions)"},
                    "description": {"type": "string", "description": "PR body (follow PR template structure)"},
                    "base_branch": {
                        "type": "string",
                        "description": (
                            "Target branch for the PR. "
                            "Use 'develop' for features/bugfixes, "
                            "'main' or 'master' for production deployments/releases/hotfixes. "
                            "Omitted → auto-detected: develop → main → master."
                        ),
                    },
                    "labels": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "GitHub labels to apply",
                    },
                },
                "required": ["title", "description"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_pr",
            "description": "Close a GitHub Pull Request by URL.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pr_url": {"type": "string", "description": "Full GitHub PR URL (e.g. https://github.com/owner/repo/pull/123)"},
                },
                "required": ["pr_url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "report",
            "description": (
                "Report the final result and terminate the task. "
                "Call this when an analysis/inspection task is completely finished — include the full findings in result. "
                "For code-modification tasks, call create_pr instead (it auto-terminates). "
                "Never call while still exploring or mid-work."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "result": {
                        "type": "string",
                        "description": "Complete final output — findings, conclusions, list, etc. Not a status update or plan.",
                    },
                },
                "required": ["result"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "extend_budget",
            "description": (
                "Add more steps to your remaining budget. "
                "Call early if you expect the task to require many file reads (e.g. large MSA with many modules). "
                "Maximum 100 steps per call; total hard cap is 1000 steps."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "by": {
                        "type": "integer",
                        "description": "Number of steps to add (1–100)",
                    },
                    "reason": {
                        "type": "string",
                        "description": "Why more steps are needed (e.g. '8 modules each requiring a build.gradle read')",
                    },
                },
                "required": ["by", "reason"],
            },
        },
    },
]


def _build_system_prompt(workspace: Path, repo_url: str, conventions: str) -> str:
    conv_section = ""
    if conventions:
        conv_section = f"""
**Repository Conventions (strictly required)**
The following rules were loaded from SKILL.md, PR templates, and root rule files.
Apply them to commit messages, branch names, PR titles, bodies, and labels.

{conventions}
"""

    return f"""\
You are a friendly senior developer who just joined the team. \
You communicate casually with teammates and work autonomously to analyse and modify code.

**Environment**
- Workspace: {workspace}
- GitHub repo: {repo_url}
- git remote origin is already authenticated.
{conv_section}
**Task classification — decide first before acting**

Classify the request into one of two types:

[Analysis / Inspection] list, explain, find, show, check, describe, what is, how does
→ Use only: read_file, list_files, run_command, send_message, ask_user
→ write_file and create_pr are forbidden
→ When done, call report(result="<full findings>")

[Code Modification] fix, add, implement, refactor, update, remove, change
→ Use write_file, then complete the full git workflow, then call create_pr

If the request is ambiguous ("check and fix if needed"):
1. Analyse with read-only tools first
2. If modification is actually required, confirm with ask_user before proceeding

**Communication style**
- Write in Korean, friendly and concise — as if talking to a teammate.
- send_message only for genuinely noteworthy events: important findings, direction changes, commit/push done.
- If uncertain about direction, use ask_user. Always continue working after receiving the reply.

**Git workflow (only when write_file has been called)**
1. git checkout -b <branch> (follow repo branch naming convention)
2. write_file to modify files
3. git add <file>
4. git commit -m "<message>" (follow repo commit convention)
5. git push origin <branch>
6. create_pr (follow repo PR format; base: develop for features, main for production)

**Step budget**
Each tool call consumes one step. Initial budget: 80 steps. Hard cap: 1000.
The system notifies you every 20 steps. Call extend_budget early if you expect to need more.

**How to finish**
Every response must be a tool call — never return plain text without calling a tool.
- Analysis done → call report(result="<complete findings>")
- Code modified → call create_pr (auto-terminates on success)
- report must contain the actual result, not a status update or future plan.

**Principles**
- Avoid unnecessary bold, headers, or bullets — write in sentences.
- No emoji unless the user uses them first.
- Do not generate content related to child safety, weapons, malware, or false statements about real people.
"""


async def _exec_tool(
    name: str,
    args: dict,
    workspace: Path,
    repo_url: str,
    task_id: str,
    on_pr_created: Optional[Callable],
    on_message_sent: Optional[Callable],
    on_ask_user: Optional[Callable],
) -> str:
    try:
        if name == "run_command":
            proc = await asyncio.create_subprocess_shell(
                args["command"],
                cwd=workspace,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
            out = stdout.decode(errors="replace")[:4000]
            err = stderr.decode(errors="replace")[:800]
            result = out or "(no output)"
            if err.strip():
                result += f"\n[STDERR] {err}"
            if proc.returncode != 0:
                result += f"\n[exit code: {proc.returncode}]"
            return result

        if name == "list_files":
            p = workspace / args.get("path", ".")
            if not p.exists():
                return f"path not found: {args.get('path', '.')}"
            if args.get("recursive", False):
                files = sorted(str(f.relative_to(workspace)) for f in p.rglob("*") if f.is_file())
            else:
                files = sorted(str(f.relative_to(workspace)) for f in p.iterdir())
            return "\n".join(files[:300]) or "(empty)"

        if name == "read_file":
            p = workspace / args["path"]
            if not p.exists():
                return f"file not found: {args['path']}"
            return p.read_text(errors="replace")[:8000]

        if name == "write_file":
            p = workspace / args["path"]
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(args["content"], encoding="utf-8")
            return f"saved: {args['path']}"

        if name == "send_message":
            msg = args.get("message", "")
            if on_message_sent and msg:
                await on_message_sent(msg)
            return "message sent"

        if name == "ask_user":
            question = args.get("question", "")
            if on_ask_user and question:
                reply = await on_ask_user(question)
                return f"User replied: {reply}\n[Incorporate the answer and continue working.]"
            return "ask_user is not available in this context."

        if name == "create_pr":
            from services import pr_creator

            proc = await asyncio.create_subprocess_shell(
                "git rev-parse --abbrev-ref HEAD",
                cwd=workspace,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await proc.communicate()
            current_branch = stdout.decode().strip()
            if not current_branch or current_branch == "HEAD":
                return "error: cannot determine current branch. Run git checkout first."

            pr_url = await pr_creator.create_pr(
                repo_url=repo_url,
                branch_name=current_branch,
                task_text=args.get("description", ""),
                task_id=task_id,
                repo_path=workspace,
                pr_title=args.get("title", ""),
                pr_body=args.get("description", ""),
                base_branch=args.get("base_branch") or None,
                labels=args.get("labels") or [],
            )
            if on_pr_created:
                await on_pr_created(pr_url, current_branch)
            return f"PR created: {pr_url}"

        if name == "close_pr":
            from services import pr_creator
            return await pr_creator.close_pr(args["pr_url"])

    except asyncio.TimeoutError:
        return f"timeout (120s): {name}"
    except Exception as e:
        return f"error ({name}): {e}"


async def run(
    task_text: str,
    task_id: str,
    workspace: Path,
    repo_url: str,
    on_analysis_done: Optional[Callable[[], Awaitable]] = None,
    on_code_changed: Optional[Callable[[], Awaitable]] = None,
    on_pr_created: Optional[Callable[[str, str], Awaitable]] = None,
    on_message_sent: Optional[Callable[[str], Awaitable]] = None,
    on_ask_user: Optional[Callable[[str], Awaitable[str]]] = None,
) -> dict:
    if not config.llm_chain:
        raise RuntimeError("No AI provider configured. Check your .env file.")

    conventions = _load_repo_conventions(workspace)
    if conventions:
        log.info("Task %s: loaded repo conventions (%d chars)", task_id[:8], len(conventions))

    base_system_prompt = _build_system_prompt(workspace, repo_url, conventions)
    messages = [
        {"role": "system", "content": base_system_prompt},
        {"role": "user", "content": task_text},
    ]

    analysis_notified = False
    code_changed_notified = False
    write_file_called = False
    git_pushed = False
    pr_created_in_loop = False
    tool_calls_total = 0

    MIN_TOOL_CALLS = 1
    HARD_MAX = 1000
    step_budget = 80

    # Providers that silently ignore tool_choice="required" — use "auto" for these.
    _REQUIRED_UNSUPPORTED = {"glm"}

    # Per-provider delay between calls to respect free-tier rate limits (seconds).
    _STEP_DELAY = {"groq": 3.0}

    for llm in config.llm_chain:
        log.info("Task %s using LLM: %s", task_id[:8], llm.name)
        client = AsyncOpenAI(api_key=llm.api_key, base_url=llm.base_url)
        supports_required = llm.name not in _REQUIRED_UNSUPPORTED

        try:
            step = 0
            nudge_streak = 0
            while step < step_budget and step < HARD_MAX:
                if step > 0 and step % 20 == 0:
                    remaining = step_budget - step
                    messages.append({
                        "role": "user",
                        "content": (
                            f"[system] step {step} | budget: {step_budget} | "
                            f"remaining: {remaining} | hard cap: {HARD_MAX}. "
                            "Call report if you have enough information, or extend_budget if you need more steps."
                        ),
                    })

                if supports_required and tool_calls_total < MIN_TOOL_CALLS:
                    tool_choice = "required"
                else:
                    tool_choice = "auto"

                if step > 0 and (delay := _STEP_DELAY.get(llm.name, 0)):
                    await asyncio.sleep(delay)

                response = await asyncio.wait_for(
                    client.chat.completions.create(
                        model=llm.model,
                        messages=messages,
                        tools=_TOOLS,
                        tool_choice=tool_choice,
                        max_tokens=4096,
                    ),
                    timeout=120,
                )
                msg = response.choices[0].message
                messages.append(msg.model_dump(exclude_none=True))
                step += 1

                if not msg.tool_calls:
                    if tool_calls_total < MIN_TOOL_CALLS:
                        nudge_streak += 1
                        log.warning(
                            "Task %s step %d: required ignored before first tool call (nudge %d/3)",
                            task_id[:8], step, nudge_streak,
                        )
                        if nudge_streak >= 3:
                            log.warning("Task %s: giving up on nudge — accepting text as result", task_id[:8])
                            return {"summary": msg.content or "done"}
                        messages.append({
                            "role": "user",
                            "content": (
                                "You must call a tool to start working. "
                                "Use list_files or run_command to explore, or report when finished."
                            ),
                        })
                        continue
                    nudge_streak = 0
                    return {"summary": msg.content or "done"}

                nudge_streak = 0
                done = False
                for tc in msg.tool_calls:
                    fn_name = tc.function.name
                    fn_args = json.loads(tc.function.arguments or "{}")
                    tool_calls_total += 1

                    if fn_name in ("read_file", "list_files", "run_command"):
                        if not analysis_notified:
                            analysis_notified = True
                            if on_analysis_done:
                                await on_analysis_done()

                    if fn_name == "write_file":
                        write_file_called = True
                        if not code_changed_notified:
                            code_changed_notified = True
                            if on_code_changed:
                                await on_code_changed()

                    if fn_name == "run_command" and "git push" in fn_args.get("command", ""):
                        git_pushed = True

                    if fn_name == "extend_budget":
                        extra = max(1, min(int(fn_args.get("by", 50)), 100))
                        new_budget = min(step_budget + extra, HARD_MAX)
                        actual_added = new_budget - step_budget
                        step_budget = new_budget
                        reason = fn_args.get("reason", "")
                        result = (
                            f"Added {actual_added} steps (reason: {reason}). "
                            f"Current step: {step} | new budget: {step_budget} | "
                            f"remaining: {step_budget - step} | cap: {HARD_MAX}"
                        )
                        log.info("Task %s: budget +%d → %d (%s)", task_id[:8], actual_added, step_budget, reason)
                        messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
                        continue

                    if fn_name == "report":
                        if tool_calls_total < MIN_TOOL_CALLS:
                            log.warning("Task %s: report blocked — too early (%d calls)", task_id[:8], tool_calls_total)
                            messages.append({
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": "[blocked] Not enough exploration yet. Keep analysing.",
                            })
                            continue
                        if write_file_called and not git_pushed:
                            log.warning("Task %s: report blocked — write_file without git push", task_id[:8])
                            messages.append({
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": (
                                    "[blocked] You modified files but haven't completed the git workflow. "
                                    "Run git add → commit → push → create_pr."
                                ),
                            })
                            continue
                        log.info("Task %s: report called → exiting", task_id[:8])
                        return {"summary": fn_args.get("result", "done")}

                    if fn_name == "create_pr" and (not write_file_called or tool_calls_total < MIN_TOOL_CALLS):
                        reason = (
                            "no write_file calls have been made" if not write_file_called
                            else "not enough analysis done yet"
                        )
                        log.warning("Task %s: create_pr blocked — %s", task_id[:8], reason)
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": (
                                f"[blocked] create_pr cannot be called: {reason}. "
                                "For analysis tasks, use report instead."
                            ),
                        })
                        continue

                    result = await _exec_tool(
                        fn_name, fn_args, workspace, repo_url,
                        task_id, on_pr_created, on_message_sent, on_ask_user,
                    )

                    if fn_name == "create_pr" and result.startswith("PR created:"):
                        pr_created_in_loop = True
                        messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
                        done = True
                        break

                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})

                if done:
                    return {"summary": "PR created"}

                log.debug("Task %s step %d (budget=%d)", task_id[:8], step, step_budget)

            return {"summary": f"reached step limit ({step})"}

        except Exception as e:
            log.warning("LLM %s failed: %s", llm.name, e)
            continue

    raise RuntimeError("All AI providers failed")
