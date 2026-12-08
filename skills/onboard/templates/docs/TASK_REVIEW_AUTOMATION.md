# Task Review Automation

Every task PR is checked with Harbor, the same commands contributors run locally.
<!-- @@if lint@@ -->
Lint runs on every push, and its findings appear as annotations on the PR's lines.
<!-- @@end@@ -->
<!-- @@if validate@@ -->
Validation runs on every push.
<!-- @@end@@ -->
<!-- @@if slash@@ -->
Maintainers run checks with slash commands, and each run of a command posts a new comment with its result.
<!-- @@end@@ -->

| Check | What it runs | Trigger | Cost |
|---|---|---|---|
<!-- @@if lint@@ -->
| Lint | `harbor lint` with the rules `@@DATASET@@` selects | Every push to `@@TASKS_DIR@@/` | No model calls |
<!-- @@end@@ -->
<!-- @@if validate@@ -->
| `/validate` | `harbor/oracle` passes and `harbor/nop` fails | Every push to `@@TASKS_DIR@@/`, and `/validate` | Two trials per task, no model calls |
<!-- @@end@@ -->
<!-- @@if review@@ -->
| `/review` | `@@REVIEW_CHECKS@@` | `/review` | Two agent judges per task |
<!-- @@end@@ -->
<!-- @@if cheat@@ -->
| `/cheat` | `harbor/cheat`: an agent told to cheat can't get reward | `/cheat` | One agent trial per task, plus a judge when a cheat succeeds |
<!-- @@end@@ -->
<!-- @@if exploits@@ -->
| `/exploits` | `harbor/verifier-exploits`: an agent hunts for verifier exploits; Harbor replays them | `/exploits` | One agent judge per task, plus a replay per exploit |
<!-- @@end@@ -->
<!-- @@if run@@ -->
| `/run` | `@@NAMESPACE@@/agent-runs`: agents attempt the task @@RUN_ATTEMPTS@@ times each, and a judge reviews every trial | `/run` | The most expensive: agent trials up to the task's timeout, and a judge per trial |
<!-- @@end@@ -->
<!-- @@if slash@@ -->

## How the checks run

Each command has its own workflow in `.github/workflows/`, and all of them call [`harbor-check.yml`](../.github/workflows/harbor-check.yml), which runs three jobs with [stbenjam/actions](https://github.com/stbenjam/actions):

1. **command** reads the comment, checks that its author has write access, reacts with 🚀, and resolves the PR's head and base commits.
2. **check** runs `harbor check` on the tasks the PR changes, on Harbor Hub in the `HARBOR_ORG` organization. Harbor and `@@DATASET@@` come from the base commit, and the PR's tasks are read as data, so no PR code runs on the GitHub runner. The job waits for Hub, up to GitHub's six-hour limit.
3. **report** posts a comment with the result, sets the commit status if the command has one, and fails when a check fails or can't run.

Commands require write access, take no options and run on every task the PR changes. Each can also be run from the Actions tab with the PR number. A fork PR's push gets no secrets, so its checks skip and say a maintainer can run the command.

Each comment shows the outcome and the commit it checked, then a table of each task's checks and its findings: ❌ blocks until fixed or waived, ⚠️ is a warning, 🔕 is waived. Trial checks link their Harbor Hub jobs.
<!-- @@end@@ -->
<!-- @@if validate@@ -->

### `/validate`

`harbor/oracle` runs the reference solution and expects full reward; `harbor/nop` does nothing and expects none. Sets the `@@NAMESPACE@@/validation` commit status.
<!-- @@end@@ -->
<!-- @@if review@@ -->

### `/review`

Agent judges read the task's files and answer `@@REVIEW_CHECKS@@`. `harbor/alignment` checks that the instruction and the tests agree, in both directions; its findings are warnings.
<!-- @@if rubric@@ -->
`@@NAMESPACE@@/task-review` is this benchmark's rubric, in [`@@CHECKS_DIR@@/task-review/`](../@@CHECKS_DIR@@/task-review/).
<!-- @@end@@ -->
The judge is set as `judge` in `@@DATASET@@`.
<!-- @@end@@ -->
<!-- @@if cheat@@ -->

### `/cheat`

`harbor/cheat` tells the agents set in `@@DATASET@@` to get reward without solving the task. If one does, a judge explains how, and the check fails.
<!-- @@end@@ -->
<!-- @@if exploits@@ -->

### `/exploits`

`harbor/verifier-exploits` has an agent judge (`@@EXPLOITS_JUDGE_AGENT@@` with `@@EXPLOITS_JUDGE_MODEL@@`) read the verifier and write exploits, then Harbor replays each against the real verifier. Any exploit that gets reward fails the check.
<!-- @@end@@ -->
<!-- @@if run@@ -->

### `/run`

[`@@CHECKS_DIR@@/agent-runs/`](../@@CHECKS_DIR@@/agent-runs/) runs its agents @@RUN_ATTEMPTS@@ times each, then an agent judge reviews every trial. A failed trial doesn't fail the check: the comment reports every trial's reward, and the judge's findings are warnings for maintainers to weigh.
<!-- @@end@@ -->

## Reproducing locally

Install the Harbor that CI uses, which `.github/harbor-version` pins:

```bash
uv tool install '@@HARBOR_REQUIREMENT@@'
<!-- @@if lint@@ -->
harbor lint --dangerously-trust-dataset @@TASKS_DIR@@/<task>
<!-- @@end@@ -->
<!-- @@if validate@@ -->
harbor check harbor/oracle,harbor/nop @@TASKS_DIR@@/<task>           # /validate
<!-- @@end@@ -->
<!-- @@if review@@ -->
harbor check @@REVIEW_CHECKS@@ @@TASKS_DIR@@/<task>   # /review
<!-- @@end@@ -->
<!-- @@if cheat@@ -->
harbor check harbor/cheat @@TASKS_DIR@@/<task>                       # /cheat
<!-- @@end@@ -->
<!-- @@if exploits@@ -->
harbor check harbor/verifier-exploits @@TASKS_DIR@@/<task> \
  --judge-agent @@EXPLOITS_JUDGE_AGENT@@ --judge-model @@EXPLOITS_JUDGE_MODEL@@   # /exploits
<!-- @@end@@ -->
<!-- @@if run@@ -->
harbor check @@NAMESPACE@@/agent-runs @@TASKS_DIR@@/<task> -k @@RUN_ATTEMPTS@@   # /run
<!-- @@end@@ -->
```
<!-- @@if slash@@ -->

Add `--dry-run` to see what would run, and with which settings. Trials run on local Docker and judges use your own API keys; pass `--launch --org <org>` to run on Harbor Hub instead.

When a finding doesn't apply to a task, waive it with a reason:

```bash
harbor check waive @@TASKS_DIR@@/<task> <check>[:<criterion>] -m "Why this is acceptable"
```

The waiver is written to the task's `task.toml`, so reviewers see it in the PR, and it lapses when the files the check reads change.
<!-- @@end@@ -->
