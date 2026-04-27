# Cowork Agent System

Discord @멘션으로 GitHub 레포를 AI가 분석·수정하고 PR을 자동으로 올려주는 에이전트 봇.

## 스택

Python · discord.py · Docker · Groq / DeepSeek / GLM (fallback chain) · PyGitHub

## 빠른 시작

```bash
cp .env.example .env   # 토큰 입력
# bot/config/repos.yml 에 레포·채널·유저 등록
docker compose build && docker compose up -d
```

## 명령어

```
@봇 <작업 설명> [GitHub URL]
@봇 작업 목록 / 작업 취소 <id> / PR 닫기 <URL> / 도움말
```

## 라이선스

[MIT](LICENSE)
