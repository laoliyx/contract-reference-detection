# Review checklist

Every pull request is reviewed by a reviewer who did not write it, against
this list, before the owner merges. Findings are posted on the pull request
as Critical, Important or Minor. Critical and Important are fixed before the
merge; Minor are fixed or noted with a reason. A reviewer who is wrong is
answered with reasoning and evidence, not ignored.

## Research rules (the reviewer must check these; a generic review will not)

1. Detector inputs carry no target label, fix code, audit text or scoring position. Look at what `detection.request.build` can place in a slot and at what the tests feed it.
2. No model acts as a judge anywhere in scoring, tallying or report generation. `evaluation/` may count; it may not ask a model whether an answer is right.
3. Frozen prompt profiles are not edited. `prompts/<name>/prompt.md`, `profile.json` and `golden.json` change only in a new directory. The golden test must stay green without updating a pinned digest.
4. Every request body sets `max_tokens`, and the value is the model's registered maximum. `execution.runner.payload` refuses a body without it.
5. The request body is archived before the call. `execution.runner.receive` writes `request_body.json` first and never overwrites.
6. Counts are kept apart: cells, calls, retries. A tally that merges them is wrong even when its arithmetic is right.
7. Every function and method has an English docstring that states what it does; ruff checks presence, review checks truth.
8. The repository holds no research-workspace path, key, token, provider code or dataset. `check.py` fails on any tracked file over 500 KB, on a secret-looking file name, and on a recognised key format inside a tracked file; the reviewer reads the diff for everything else.

## Engineering rules

9. Behaviour that is ported is verified by a differential run against its source, and the comparison is named in the pull request.
10. Tests cover the behaviour the change claims, with synthetic inputs only; a change without a test says why.
11. Public functions state their inputs, outputs, side effects and raised errors in the docstring.
12. No new dependency without the module that needs it landing in the same change.
13. Profile options and registered names are validated; an unknown name is an error, never a default.

## How the reviewer works

- Read-only on the checkout: `git show`, `git diff`, `git log`, the test suite and `python check.py` are allowed; nothing is modified, committed or pushed.
- The reviewer receives the change description, the plan or requirement, the git range, and this list. It does not receive the author's session history.
- Output: findings (severity, file and line, what is wrong, why it matters, suggested fix), then "declined to judge" (behaviour considered and set aside, with the reason), then a verdict.
