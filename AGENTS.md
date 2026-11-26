# AGENTS.md

This file provides guidance to all AI Agents when working with code in this repository.

## Project

BLACKBOX is a local distributed-systems observability and chaos engineering lab. The initial checkout is empty. Update this file as the implementation establishes the actual components.

## Commands

```sh
git ls-remote origin  # Inspect remote refs.
```

## Runtime Dependencies

The initial checkout has no runtime dependencies.

## Architecture

The initial checkout has no application entry points or data flow.

## Misc

For the initial BLACKBOX build, the user authorized milestone commits and pushes to `main`. This exception ends when the initial build is handed off.

## General Working Rules (User Preferences)

- **Ignore `./temp/` completely.** Never read from it. It is the User's scratchpad.
- **Never `git commit` or `git push`.** The User reviews and commits by hand. `git pull` is fine.
- **Keep it simple.** Treat this as a hobby project unless told it is production. Don't overengineer.
- **No tests** unless the user asks. You may ask before a coding session starts.
- **Minimal comments.** Use descriptive names so the code explains itself.
- **Docs:** don't write a new `.md` per change. Ask first. If yes, update an existing `.md` or this file.
- **Python:** use `uv`, not pip, unless the project already uses pip. Keep `pyproject.toml` complete and current.
- **JS/TS:** use Bun for packages and scripts. Prefer TS over JS unless told otherwise.
- **New frontends:** latest Next.js unless told otherwise. **New backend APIs:** FastAPI.
- **Repo layout:** prefer a monorepo unless told otherwise.
- **CLI scaffolding (`bunx`/`npx`, etc.):** pass every option as flags so nothing prompts interactively. Ask the user about choices first if needed.
- **Docker:** use multi-stage builds and small base images. Multiple containers → Dockerfiles plus a `docker-compose.yml`.
- **Stop servers after verification.**. If you start a continious running server process for verification, **STOP IT** after use. Do NOT keep ports occupied and running things. User may run other apps which can cause port conflicts.
- Keep `.gitignore` and `.env.example` in sync with changes.
- Use `./agent_temp` (gitignored) as a personal scratchpad for yourself or temp scripts/ data etc.
