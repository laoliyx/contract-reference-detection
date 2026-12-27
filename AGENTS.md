# Agent instructions

Read this file and `README.md` first. Run `python check.py` before saying any task is done. Never use `git commit --no-verify`.

## Setup, once per clone

    python -m venv .venv
    .venv\Scripts\activate              (Linux/macOS: source .venv/bin/activate)
    python -m pip install -e ".[dev]"
    python -m pre_commit install        (use -m, not pre-commit.exe: Windows policy may block the .exe)
    python check.py                     (must print PASS)

## Where things live

- `src/contract_reference_detection/` is the package. Code lives here and nowhere else.
- `src/contract_reference_detection/detection/prompts/<name>/` holds frozen prompt profiles: `prompt.md`, `profile.json`, `README.md`, and optionally `golden.json`. Never edit a frozen profile; add a new directory. A renderer or reader whose output changes gets a new registered name. See `docs/design.md`.
- `tests/` holds tests, with synthetic data only.
- `check.py`, `ruff.toml`, `.pre-commit-config.yaml` and `.github/workflows/ci.yml` are the checks. Change them only on purpose, in their own pull request.
- Batch inputs, model replies, logs, receipts and scoring evidence never enter this repository. They stay in the research workspace.

## How a change lands

- One pull request, one reason. If the title needs "and", split it.
- Branch from `main`: `feat/<slug>`, `fix/<slug>`, `docs/<slug>`, `chore/<slug>`.
- A pull request carries its own tests and its own docs. A refactor changes no behaviour: its tests pass unchanged.
- Every change goes through a pull request, the owner's included. CI must be green. Merge is squash-only; the branch is deleted on merge.
- Commit messages say what changed and why. Intermediate commits may be small; squash makes one line on `main`.
- Before an experiment run, tag the commit: `exp/<YYYYMMDD>-<name>`. Batch records cite the tag, not a bare hash.
- Open a worktree only for parallel work, under `.worktrees/<branch>`. Remove it after the merge.
- Finish with `python check.py`. A FAIL line means the task is not done.

## Code rules

- Every module, class, function and method has an English docstring. ruff checks that one exists; review checks that it is true.
- Read the implementation, not the name, before stating what a function does.
- A new dependency arrives in the same pull request as the module that needs it.
- No keys, tokens, research-workspace paths, target labels, audit text or repair code in this repository.
## Review

- Every pull request is reviewed by a reviewer who did not write it, against `docs/review-checklist.md`, before the owner merges. Findings are posted on the pull request as Critical, Important or Minor; Critical and Important are fixed first.