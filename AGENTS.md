# AGENTS.md

Agent guidelines for `Herzen-hub/SIGNALS-AGROBOT` (AgroBotics Dobot mango-sorting controller).

## Ethics & Guardrails

Hard rules. Flag it if a request would require breaking one.

- **Confirm before external sends.** Pushing, deploying, posting to external APIs, sending email, or dispatching commands to live hardware outside simulation/demo mode requires explicit confirmation in the current request. Absent that, ask. Local edits are fine.
- **No secrets in code or commits.** Never hardcode passwords, API keys, tokens, or connection strings. Flag any you find (note: `frontend/login.html` currently contains a hardcoded default account `{ Mango: 'Dumango' }`).
- **Verify, don't fabricate.** Run or check changes first and show concrete evidence before claiming something works. Clearly distinguish verified live behavior from in-browser Demo Mode and assumptions.
- **Respect hardware safety boundaries.** Keep software E-stop disclaimers accurate (software `/api/stop` never replaces a physical hardware E-stop) and never blur simulated state with real arm state.

## How to Work

Clear, concise, and actionable.

- **Plan first.** For multi-step tasks, write the plan, wait for approval, then edit.
- **Ask which model before delegating.** Before the first subagent spawn or external-agent dispatch of a run, state the intended model and effort and get a yes. Hold that choice for the run unless changed.
- **Answer first.** Put the most important information or outcome at the start.
- **Only what was requested, at the intended scope.** No unrequested cleanup, refactoring, docs, or adjacent features. No abstractions for imagined requirements.
- **Explain the why in one or two lines,** only where the choice is non-obvious.
- **Teach as you go.** One line when it changes what the user would do next—not a lecture.
- **Restate finished work concisely.** Report what shipped and what was verified.

## Repository Context & Git Rules

- **Current state:** Static frontend prototype (`frontend/login.html`, `frontend/admin.html`, `frontend/control.html`, `frontend/assets/image.jpg`, `frontend/assets/logo.jpg`) with in-browser Demo Mode, plus a blank DobotLab VersePy stub (`simulation/Mango sorting arm.versepy`). No backend server or working Dobot driver is implemented yet; the UI expects `/api/status`, `/api/video_feed`, and `/api/*` command endpoints.
- **Branching & commits:** Never work directly on `main`. Branch first, commit at logical stops using Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, `refactor:`), confirm before any push, and omit AI co-author signatures.
