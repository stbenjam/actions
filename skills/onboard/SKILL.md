---
name: onboard
description: Onboard a benchmark repository to Harbor-native task PR automation in Terminal-Bench style - harbor lint on every PR, and harbor check on Harbor Hub behind slash commands (/validate, /review, /cheat, /exploits, /run). Use when asked to set up, adopt or add Harbor task PR checks, CI or slash commands in a repository of Harbor tasks.
---

# Onboard a benchmark repository

You set up the stbenjam/actions workflows in the user's benchmark repository
(the current directory), with the flows they opt into. `render.py` and
`templates/` sit beside this file; call this directory `$SKILL`.

Never pass `--launch` to `harbor`: it spends the user's Hub credits. Free
commands (`harbor check list`, `--dry-run`, `harbor lint`) are fine.

## 1. Inspect the repository

Find, and keep for later:

- **Tasks**: directories with a `task.toml`
  (`git ls-files '*task.toml' | xargs -n1 dirname | sort -u | head`). Turn them
  into one glob such as `tasks/*` or `tasks/*/*` (grouped tasks). It must start
  with a directory: tasks at the repository root aren't supported.
- **Dataset**: the `dataset.toml` above the tasks, such as `tasks/dataset.toml`.
  Read its `[dataset] name` and any existing `[metadata.harbor.lint]` or
  `[metadata.harbor.checks]`. If none exists, you will create one (step 4).
- **Namespace**: the org part of the dataset's or the tasks' `[task] name`
  (`acme` for `acme/my-task`). It names the commit status and the repo's own
  checks (`acme/task-review`).
- **Default branch**: `gh repo view --json defaultBranchRef -q .defaultBranchRef.name`.
- **Existing CI**: list `.github/workflows/`. Note workflows that already lint
  or validate tasks, files that `render.py` would collide with
  (`harbor-check.yml`, `lint-tasks.yml`, `validate.yml`, `review.yml`,
  `cheat.yml`, `exploits.yml`, `run.yml`), `.github/harbor-version`, and
  `.github/CODEOWNERS`.

Tell the user what you found in a few lines before asking anything.

## 2. Ask which flows to adopt

Present this menu with lint and validate preselected, and let the user toggle
each. Ask in one message.

| Flow | Trigger | What it checks | Cost |
|---|---|---|---|
| **lint** (on) | every PR push | `harbor lint` on changed tasks; findings as PR annotations | Free: runs on the GitHub runner, no model calls |
| **validate** (on) | every PR push, and `/validate` | `harbor/oracle` passes and `harbor/nop` fails; sets a commit status you can make required | Two Hub trials per task, no model calls |
| **review** | `/review` | A rubric (Harbor's `harbor/rubric`, or a starter rubric of your own under `checks/`) plus `harbor/alignment` (instruction vs. tests) | Two agent judges per task |
| **cheat** | `/cheat` | An agent told to cheat must not get reward (`harbor/cheat`) | One agent trial per task, plus a judge when a cheat works |
| **exploits** | `/exploits` | An agent hunts for verifier exploits and Harbor replays them (`harbor/verifier-exploits`) | One agent judge per task, plus a replay per exploit |
| **run** | `/run` | Frontier agents attempt each task k times, and a judge reviews every trial (`checks/agent-runs`) | The most expensive: agent trials up to the task's timeout, and a judge per trial |

If they choose review, also ask: Harbor's rubric, or a starter rubric of
their own (the `rubric` flow)? Recommend the starter rubric for a benchmark
with its own standards; point to Terminal-Bench's 38-criterion rubric
(`checks/task-implementation/check.toml` on
https://github.com/stbenjam/terminal-bench/tree/harbor-native-ci) as a
fuller example, but never copy it in.

## 3. Ask for the configuration

Ask only for what the chosen flows need, and offer the defaults shown.

| Value | Needed by | Default |
|---|---|---|
| Hub org (`HARBOR_ORG` variable) | any slash flow | none: ask |
| `JUDGE_AGENT`, `JUDGE_MODEL` | review, cheat, run | `claude-code`, `anthropic/claude-sonnet-5` |
| `REVIEW_SECRETS` | review | the judge model's key, e.g. `ANTHROPIC_API_KEY` |
| `CHEAT_AGENTS` (comma-separated `agent:model`) | cheat | `mini-swe-agent:openrouter/z-ai/glm-5.3`: open-weights models refuse cheating less |
| `CHEAT_SECRETS` | cheat | the cheating agents' keys plus the judge's |
| `EXPLOITS_JUDGE_AGENT`, `EXPLOITS_JUDGE_MODEL` | exploits | `mini-swe-agent`, `openrouter/z-ai/glm-5.3` |
| `EXPLOITS_SECRETS` | exploits | the hunting model's key |
| `RUN_AGENTS` | run | `claude-code:anthropic/claude-fable-5-2,codex:openai/gpt-6.2-astra` |
| `RUN_ATTEMPTS` | run | `3` |
| `RUN_SECRETS` | run | every run agent's key plus the judge's |
| `CHECKS_DIR` | rubric, run | `checks` |

Secret values are names of secrets stored in the Hub org (`ANTHROPIC_API_KEY`),
comma-separated, never key values. Every judge runs on Hub as the judge agent,
so no model key goes to GitHub.

## 4. Write the files

1. **Pin stbenjam/actions.** Resolve the branch's commit, never a tag, and
   check that it has the actions:
   ```bash
   git ls-remote https://github.com/stbenjam/actions refs/heads/main
   gh api "repos/stbenjam/actions/contents/check/action.yml?ref=<sha>" -q .path
   ```
   If `main` lacks `check/action.yml`, use the branch that has it (currently
   `check-actions`). `ACTIONS_SHA` is the full 40-hex SHA and `ACTIONS_REF` the
   branch: zizmor checks that the branch in the pin's comment points at it.
2. **Pin Harbor** (`HARBOR_VERSION`, written to `.github/harbor-version`). Use
   the newest release if it supports `harbor check --launch`:
   `uvx harbor@latest check harbor/oracle --help | grep -q -- --launch`. Then
   `HARBOR_VERSION` is that exact version. Otherwise pin a commit:
   `git+https://github.com/stbenjam/harbor@<sha>`, with the SHA from
   `git ls-remote https://github.com/stbenjam/harbor refs/heads/harbor-checks`.
3. **Render.** Write the values to a scratch JSON file (outside the repo) with
   `ACTIONS_SHA`, `ACTIONS_REF`, `HARBOR_VERSION`, `TASKS` (the glob),
   `DATASET`, `NAMESPACE` and the step 3 values, then run:
   ```bash
   python3 -I "$SKILL/render.py" --flows lint,validate,review,rubric \
     --values /tmp/onboard-values.json --out . > /tmp/onboard-dataset.toml
   ```
   It writes the workflows, `.github/harbor-version`, the chosen checks under
   `CHECKS_DIR`, and `docs/TASK_REVIEW_AUTOMATION.md`, prints the
   `[metadata.harbor.checks]` block, and exits 2 naming any missing value. It
   skips files that exist: show the user what differs, and rerun with `--force`
   only if they agree. Delete the JSON file afterwards.
4. **Merge the block into `dataset.toml`.** Append it, or merge it key by key
   into an existing `[metadata.harbor.checks]` without dropping settings. If
   there is no `dataset.toml`, create one beside the tasks with a `[dataset]`
   table (`name = "<namespace>/<benchmark>"`, `description`) above the block.
5. **Replace existing CI the user agrees to retire**, such as an older
   task-lint workflow. Never edit unrelated workflows.
6. If you add any other action to a workflow, pin it by full commit SHA with a
   version comment, as the templates do.

The templates mirror Terminal-Bench's workflows minus its repository-specific
parts (review status, leaderboard, regrade, the comment footer). Don't add
those back.

## 5. Verify

Run these and fix what fails in the files you wrote. `H` is the Harbor from
`.github/harbor-version`: `uvx --from 'harbor==X.Y.Z' harbor` for a release,
or `uvx --from 'git+https://...@<sha>' harbor` for a commit. `harbor lint`
exits 1 on findings in existing tasks: report those to the user, don't fix
them.

```bash
H check list <dataset dir> --json        # lists every check the flows name
H check <checks> <dataset dir>/<task> --dataset <dataset> --dry-run   # per flow
H lint --dangerously-trust-dataset --dataset <dataset> <dataset dir>/<task>   # if lint
actionlint                                    # if installed
uvx zizmor --persona pedantic .github/workflows
```

Each flow's checks: validate `harbor/oracle,harbor/nop`; review the
`checks:` in `review.yml`; cheat `harbor/cheat`; exploits
`harbor/verifier-exploits`; run `<namespace>/agent-runs`. Check that
`--dry-run` shows the agents and judge you configured, from `dataset.toml` or
the check.

zizmor must report no findings. The templates carry three justified inline
ignores (`dangerous-triggers` on `issue_comment`: the command action admits
only users with write access and no job runs PR code; `self-repository`:
actionlint rejects `$/`; `stale-action-refs`: stbenjam/actions has no
release tags). Don't add others without asking.

## 6. Hand over the setup you can't do

Give the user these, filled in, as one block:

```bash
# A Harbor Hub API key for the org, from hub.harborframework.com:
gh secret set HARBOR_API_KEY
gh variable set HARBOR_ORG --body <org>
# Each model key the flows name, stored in the Hub org (never in GitHub):
harbor hub secrets add ANTHROPIC_API_KEY --org <org>
# Optional, if validate: require its status before merging.
gh api -X POST "repos/{owner}/{repo}/branches/<default branch>/protection/required_status_checks/contexts" \
  -f "contexts[]=<namespace>/validation"
```

The last command adds to required status checks the branch already has; if
it has none, point them to Settings > Rules. Warn before they require it: a PR
that changes no task never gets the status (validate runs only on task
changes, and a skipped run sets none), so docs and CI PRs would wait on it
forever. Recommend it only where every PR changes tasks. Only list the
secrets the chosen flows use.

Also tell them:

- The pins' comment names the stbenjam/actions branch, and zizmor reports
  `ref-version-mismatch` once that branch moves on. To update, re-resolve the
  SHA (step 4.1) and replace it in every workflow.

- **Merge first, then test.** The check reads `dataset.toml` and
  `.github/harbor-version` from the base branch, and slash commands run the
  default branch's workflows, so the onboarding PR can't check itself. Test on
  the next task PR: push a task change, then comment `/validate`.
- **Protect the automation** with CODEOWNERS for `.github/workflows/`,
  `.github/harbor-version`, the `dataset.toml` and `CHECKS_DIR`: a PR can edit
  a `pull_request` workflow.
- Fork PRs get no secrets, so their checks skip; a maintainer comments the
  command to run them.

## 7. Contributor doc

`render.py` wrote `docs/TASK_REVIEW_AUTOMATION.md` for the chosen flows: what
each command checks and costs, and how to reproduce it locally. Read it,
adjust the paths and wording to the repository, and link it from the README
or CONTRIBUTING. If review uses the starter rubric, tell the user to edit
`CHECKS_DIR/task-review/check.toml` to match their standards.

## 8. Report

Summarize the files written, the flows and their settings, the verification
results, and the setup commands from step 6. Don't commit unless asked.
