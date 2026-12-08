# Actions

> [!WARNING]
> This repository is a prototype and not meant for general use yet. Its
> actions and their inputs may change without notice.

GitHub Actions for [Harbor](https://github.com/harbor-framework/harbor) datasets.

## `lint`

Lints the task directories a pull request changes with `harbor lint`, putting
findings on the pull request's lines, without running code from the pull
request.

```yaml
name: harbor lint
on: pull_request  # Never pull_request_target.
permissions:
  contents: read
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: harbor-framework/actions/lint@<commit-sha>
        with:
          tasks: tasks/*                 # Or tasks/*/* for tasks in groups.
          dataset: tasks/dataset.toml
          harbor-version: "X.Y.Z"        # Or set it in .github/harbor-version.
```

It checks out the pull request's merge commit and its base commit separately.
Harbor, `dataset.toml` and the dataset's rule files come from the base commit,
and `harbor lint --dangerously-trust-dataset --dataset` trusts only that
dataset; the pull request's tasks are only read. A changed task is a directory
matching `tasks` with a `task.toml` or `instruction.md`, before or after the
merge, and must not be a symlink or submodule or hold symlinks that leave it.

- Runs on `pull_request`, on Linux runners only.
- A task's own `[metadata.harbor.lint]` settings still apply; changes to them
  show in the pull request's diff.
- GitHub shows only the first 10 annotations of a step inline, so the step
  summary lists every finding.
- Protect the workflow file itself (for example with CODEOWNERS): on
  `pull_request`, a pull request can edit the workflow that calls this action.

Requires a Harbor release with dataset rules, `--dataset` and
`--dangerously-trust-dataset`
([harbor-framework/harbor#4506](https://github.com/harbor-framework/harbor/pull/4506));
until then, set `harbor-version` (or `.github/harbor-version`) to
`git+https://github.com/harbor-framework/harbor@<commit-sha>`, or pin
`harbor-package` to a commit.

## `command`, `check` and `report`

Run `harbor check` on the tasks a pull request changes, with its trials on
Harbor Hub, and post the result as a
comment and a commit status. They run on `pull_request`, and on a slash
command such as `/review` that a user who can push comments on a pull
request. They are three jobs, so that the job holding your keys has a
read-only token, and the jobs that can write hold no keys:

- **`command`** decides whether the run checks a pull request, and which
  commit: on `pull_request`, the event's head; on an `issue_comment` whose
  first line is `/<command>` (or `/<command> <args>`) by a user with write,
  maintain or admin permission, the pull request's head at that moment, with
  a 🚀 reaction; on `workflow_dispatch`, its `pr` input's head. Its outputs:
  `run`, `pr`, `head-sha`, `base-sha` (the base branch's tip), `base-ref` and
  `args`. It checks nothing out.
- **`check`** checks out the head as data, finds the tasks changed since the
  merge base, and runs `harbor check CHECKS --launch --yes --org ORG
  --dataset <base>/DATASET` on them. Harbor's version and `dataset.toml`
  come from the base commit, and every trial and agent judge runs on Harbor
  Hub, so nothing from the pull request runs on the runner; there is no
  local-trial mode. It uploads an artifact named `name` with `report.json`,
  `comment.md` and `meta.json`, and sets `outcome` (`pass`, `fail`, `error`
  or `skipped`). Findings never fail this job.
- **`report`** downloads that artifact, adds a new comment for the run (earlier
  runs' comments stay), sets the commit status `status-context` on the head,
  and fails the job if the outcome is in `fail-on` (`fail,error`).

![The command job (write, no keys) passes the head to the check job (keys, read-only), which reads it as data and runs harbor check with trials on Harbor Hub; the report job (write, no keys) posts the comment and status.](docs/diagrams/check-jobs.svg)

```yaml
name: harbor review
on:
  pull_request:  # Never pull_request_target.
  issue_comment:
    types: [created]
  workflow_dispatch:
    inputs:
      pr:
        description: The pull request to review.
        required: true
permissions: {}
jobs:
  command:
    runs-on: ubuntu-latest
    permissions:
      pull-requests: write  # The reaction on the comment.
    outputs:
      run: ${{ steps.command.outputs.run }}
      pr: ${{ steps.command.outputs.pr }}
      head-sha: ${{ steps.command.outputs.head-sha }}
      base-sha: ${{ steps.command.outputs.base-sha }}
    steps:
      - id: command
        uses: harbor-framework/actions/command@<commit-sha>
        with:
          command: review

  check:
    needs: command
    if: needs.command.outputs.run == 'true'
    runs-on: ubuntu-latest
    permissions:
      contents: read
    env:
      HARBOR_API_KEY: ${{ secrets.HARBOR_API_KEY }}  # The only secret it needs.
    steps:
      - uses: harbor-framework/actions/check@<commit-sha>
        with:
          checks: harbor/rubric,harbor/oracle,harbor/cheat
          head-sha: ${{ needs.command.outputs.head-sha }}
          base-sha: ${{ needs.command.outputs.base-sha }}
          pr: ${{ needs.command.outputs.pr }}
          org: my-org                       # Trials run under this Hub org,
          stored-secrets: ANTHROPIC_API_KEY # with its secrets for agents and judges.
          tasks: tasks/*
          dataset: tasks/dataset.toml
          name: review
          title: Review
          footer: |
            | Command | Runs |
            | --- | --- |
            | `/review` | The rubric, the oracle and the cheat check |

  report:
    needs: [command, check]
    if: always() && needs.command.outputs.run == 'true'
    runs-on: ubuntu-latest
    permissions:
      pull-requests: write
      statuses: write
    steps:
      - uses: harbor-framework/actions/report@<commit-sha>
        with:
          artifact: review
          status-context: my-dataset/review
```

`check` takes more inputs: `harbor-version` (an exact version or
`git+https://...@<full commit SHA>`; by default `.github/harbor-version` on
the base commit, which holds either), `agents` (comma-separated
`AGENT:MODEL`, for `-a`), `attempts` (`-k`), `judge-agent` and
`judge-model`. `report` takes `skipped-status`, the commit status for a
skipped run (by default it sets none).

The comment follows Terminal-Bench's CI comments. It starts with a hidden
`<!-- harbor-check:<name> -->` marker and a bold title (`title`, or one
named for the checks, such as **Task Validation**), then, for each task:

- **`harbor/oracle` and `harbor/nop`**: one `| Oracle | Nop |` row with each
  trial's reward, agent and test time.
- **A trial check** (`harbor/cheat`, or a steps check whose first step runs
  trials): a row per agent and model, a column per attempt. ✅ means the trial
  did what the check wants: no reward for nop and a cheating agent, and full
  reward otherwise. Each cell shows the agent's time and cost. When later
  steps review the trials, a collapsed **Job Analysis** follows: how many
  trials failed each criterion, then each trial's summary and verdicts.
- **A judge with criteria** (`harbor/rubric`, `harbor/alignment`): the
  criteria grouped as warnings, failed, passed and not applicable, each group
  a `| Criterion | Details |` table.
- **`harbor/verifier-exploits`**: each exploit that got reward when Harbor
  replayed it, with the file it points at.
- **Anything else**: a row per finding, with its `file:line`; waived findings
  show their reason.

Then come links to the Hub jobs, `<sub>Launched from GitHub Actions for
commit abc1234.</sub>`, and the `footer`. The trials' agents, times and costs
come from each trial's `result.json`, which `check` summarizes into the
artifact's `trials.json`. Everything from the report and the trials is escaped
(no HTML, @mentions or issue references), since model judges and the pull
request's task write it, and the comment is cut to fit GitHub's limit. The
outcome comes from the checks the command named: the verdicts on a trial
step's trials are shown, not gated on.

- A run with no changed task is `skipped`. So is a run without
  `HARBOR_API_KEY`, such as on a pull request from a fork, which gets no
  secrets: its comment says a maintainer can run the command. That token is
  also read-only, so `report` writes the comment to its step summary instead.
- `harbor check` exiting 2 (a check couldn't run, or a usage error) is
  `error`; without a report, the comment points to the workflow run.
- Values given to `harbor check` (`checks`, `agents`, `org`, ...) can't start
  with `-`, so the command's `args` can feed them safely.
- A task's own `[metadata.harbor.checks]` settings and waivers still apply;
  changes to them show in the pull request's diff.
- In a private repository, give the `command` job `contents: read` too: it
  reads the base branch's tip.
- As with `lint`, a changed task must be a real directory, without symlinks
  that leave it, and you should protect the workflow file itself (for
  example with CODEOWNERS).

Requires a Harbor release with `harbor check`'s `--launch` and `--dataset`;
until then, set `harbor-version` to a Git commit.

## Onboarding a repository

[`skills/onboard`](skills/onboard/SKILL.md) is a Claude Code skill that sets
these actions up in a benchmark repository the way Terminal-Bench uses them. It
inspects the repository, asks which flows to adopt (lint and `/validate` by
default; `/review`, `/cheat`, `/exploits` and `/run` opt-in), and renders
the workflows, `.github/harbor-version`, the `[metadata.harbor.checks]`
settings, the `/run` check and a contributor doc from its templates, with every
action pinned by commit. It then verifies them with `harbor check --dry-run`
and zizmor, and lists the secrets and variables to set. Copy or symlink the
directory into `~/.claude/skills/` (or the repository's `.claude/skills/`),
then run `/onboard` in the benchmark repository.

## Layout

- `lint/`, `command/`, `check/`, `report/`: the actions, each an `action.yml`.
- `skills/onboard/`: the onboarding skill, its `render.py` and `templates/`.
- `lib/`: helpers shared by actions, in Python's standard library only, run
  with `python3 -I`.
- `tests/`: `python3 -m unittest discover -s tests`.
- `docs/diagrams/`: the README's diagram; edit `diagrams.py` and run
  `uv run docs/diagrams/diagrams.py` to redraw it.
- CI runs the tests and audits the workflows and actions with
  [zizmor](https://docs.zizmor.sh/) (pedantic); run it locally with
  `uvx zizmor --persona pedantic .`.
