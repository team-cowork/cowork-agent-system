# Cowork Agent System

Discord @멘션 한 줄로 GitHub 레포를 분석·수정하고 PR까지 자동으로 올려주는 AI 코딩 에이전트.

## 동작 흐름

```
Discord @멘션
  → 권한 검증 (유저 ID + 채널 ID)
  → 레포 clone / pull
  → AI 에이전트 루프 (Groq → DeepSeek → GLM fallback)
      run_command · read_file · write_file · create_pr · report …
  → GitHub PR 자동 생성
  → Discord 마일스톤 알림 5종
```

## 주요 기능

- **자연어 명령** — `@봇 이 레포 SQL injection 취약점 수정해줘`
- **멀티 레포** — 채널별 사전 등록 + Discord에서 URL 동적 추가
- **AI fallback 체인** — Groq (Llama 3.3) → DeepSeek → GLM-4-Flash
- **agentic 루프** — `tool_choice="required"`, `extend_budget` 도구, 최대 1000 스텝
- **브랜치 전략** — `ai-fix/<type>/<timestamp>`, develop/main 자동 선택
- **PR 자동 생성** — 제목·본문·라벨 AI 생성, base 브랜치 자동 감지
- **Discord 알림** — QUEUED → STARTED → ANALYSIS\_DONE → CODE\_CHANGED → PR\_CREATED
- **동시 작업 제한** — 최대 2개 태스크 병렬 처리
- **브랜치 자동 정리** — 로컬 24h / 원격 7d TTL

## 요구사항

- Docker & Docker Compose
- Discord 봇 토큰 (Message Content Intent 활성화 필요)
- GitHub fine-grained PAT (`contents:write`, `pull_requests:write`)
- AI API 키 — Groq / DeepSeek / GLM 중 하나 이상

## 설치

```bash
git clone https://github.com/team-cowork/cowork-agent-system.git
cd cowork-agent-system
cp .env.example .env
# .env 편집
cp bot/config/repos.yml.example bot/config/repos.yml  # 또는 직접 편집
docker compose build
docker compose up -d
```

## 환경 변수 (.env)

| 변수 | 설명 |
|------|------|
| `DISCORD_BOT_TOKEN` | Discord 봇 토큰 |
| `GITHUB_TOKEN` | GitHub fine-grained PAT |
| `GROQ_API_KEY` | Groq API 키 (권장 주 모델) |
| `GROQ_MODEL` | 기본값 `llama-3.3-70b-versatile` |
| `DEEPSEEK_API_KEY` | DeepSeek API 키 (fallback) |
| `GLM_API_KEY` | GLM API 키 (최종 fallback) |

## 레포 등록 (bot/config/repos.yml)

```yaml
repos:
  - id: my-project
    url: https://github.com/owner/my-project
    default_branch: main
    description: "내 프로젝트"
    allowed_channels:
      - "채널ID"
    allowed_users:
      - "유저ID"

dynamic_url_channels:
  - "채널ID"
```

## Discord 명령어

```
@봇 <작업 설명> https://github.com/owner/repo
@봇 <작업 설명>          ← 채널 기본 레포 사용
@봇 작업 목록
@봇 작업 취소 <task-id>
@봇 PR 닫기 <PR URL>
@봇 도움말
```

## Discord 봇 생성

1. [Discord Developer Portal](https://discord.com/developers/applications) → New Application
2. Bot 탭 → Token 복사 → `.env`에 설정
3. Privileged Gateway Intents → **Message Content Intent** 활성화
4. OAuth2 → URL Generator → `bot` 스코프 + `Send Messages`, `Read Message History` 권한
5. 생성된 URL로 서버에 초대

## 라이선스

[MIT](LICENSE)
