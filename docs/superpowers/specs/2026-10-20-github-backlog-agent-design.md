# GitHub backlog agent: design

Date: 2026-10-20. Owner: jakob1379.

**Superseded on 2026-11-21 by `2026-11-21-backlog-agent-design.md`.** The phases
are gone, and backlog triage now runs beside dependency work. This file stays as
the record of dependency work's rules and history, and those rules still apply.

## Why

The owner's GitHub backlog is mostly Dependabot noise and security alerts: 33
open Dependabot PRs and 141 open alerts (5 critical, 62 high) across 46 active
repos (recon, 2026-10-20). Fixes are usually version bumps, not code. The owner
wants this to clear itself with as little human attention as possible, and to
keep their attention for the items that really need a human.

Recon showed that most of the backlog is **not** waiting on an agent. The
existing auto-merge workflow rejects it:

- The shared workflow in 6 repos only auto-merges `semver-patch` and
  `semver-minor`. `dependabot/fetch-metadata` returns `update-type: null` for
  grouped PRs and for Nix flake-input SHA bumps, so 17 of 33 PRs are always
  skipped.
- The workflow triggers only on `opened`/`synchronize`/`reopened`, so PRs opened
  before the workflow existed (bank-focus) were never processed.
- Canvas-Code-Correction's required `test` check runs `uv audit`, which fails on
  53 lockfile vulnerabilities. No single bump clears it, so all 9 PRs are red
  forever.

So the plan has two parts: a one-time cleanup (Phase 0), then an hourly agent
that only handles what auto-merge can't (Phase 1).

## Goals

- Green Dependabot PRs merge with no human and no agent: GitHub auto-merge does
  it.
- An hourly agent drives red or stuck Dependabot PRs and uncovered security
  alerts to merged PRs, without anyone in the loop when the change touches only
  manifests, lockfiles or CI config.
- Anything that needs judgement lands with the owner as a clearly flagged review
  request, not as silent noise.

## Non-goals

- Setting up CI across repos in general. That's a separate project, later. The
  only exception is Q16 below.
- Code-scanning and secret-scanning alerts.
- The general issue and PR backlog. That's Phase 2, with Linear as the place
  where it's prioritized.
- Running when T3 is closed.

## Anti-goals (a failure even if it "works")

- Merging anything whose only "green" signal is a non-test status (CodeRabbit,
  neutral CodeQL) or that sits in a repo with no required checks.
- Dismissing a security alert. That's always the owner's call.
- Agent-made source-code changes merging without the owner reviewing them.
- Filling the owner's inbox with low-value PRs or review requests that pile up.
  Opening PRs nobody will merge is the problem being fixed, not the fix.
- Spending Opus runs on archived or dead repos.

## Scope

- In scope: non-archived, non-fork repos owned by `jakob1379` or by orgs where
  the owner is admin. Inactive but non-archived repos are in scope.
- Out of scope: archived repos (keepsake only), and forks (all have alerts
  disabled and no Dependabot PRs).
- Repos with no CI, meaning no required checks in a ruleset: the agent never
  auto-merges there. Since 2026-10-21 it still works each of their Dependabot
  PRs once, testing it locally and putting it in the review lane, paced by the
  needs-review cap (see Planning changes). Q16: pacify, br18 and brobizz-usage
  also got a "minimal CI" task.

## Definitions

- **Green:** every status check required by the default branch's ruleset has
  passed. Nothing else counts. Required checks come only from rulesets; there is
  no classic branch protection with required checks anywhere.
- **Has CI:** the default branch's ruleset has at least one required status
  check.
- **Task:** exactly one of
  - one Dependabot PR
  - one security alert, or a group of alerts for the same package in the same
    repo
  - one "fix main" job for a repo whose default branch is red
  - one "add minimal CI" job (Q16 repos only)

## Phase 0: one-time, run in this session under the owner's own `gh` login

Each step is shown to the owner and confirmed before it runs.

1. **Archived repos with open PRs: close them.** Archived repos are read-only,
   so for each one: unarchive, close every open PR with a one-line comment, then
   re-archive. Current list:
   - jga-streamlit-apps/wifi-qr-generator: 51 PRs
   - gridfinity-plate-generator: 4 (3 Dependabot + 1 pre-commit-ci)
   - ruff-explain: 1
   - talk-on-nix: 1
   - who-speaks: 1

   58 PRs in total. This needs Administration rights, which the agent token
   deliberately doesn't have.

2. **Smukfestify (Q17):** close its 3 open PRs, then archive it. It's currently
   _not_ archived; the last push was 2023-01-23.
3. **Fix the shared auto-merge workflow (Q14)** in Canvas-Code-Correction,
   homelab, jakob1379.github.io, text2ics, pymdown-symbolic-snippets and
   bank-focus. One PR per repo:
   - In `dependabot.yml`, restrict every `groups:` entry to
     `update-types: [minor, patch]`, so a group can never contain a major.
     Majors then arrive as separate, ungrouped PRs.
   - Workflow condition: auto-merge when fetch-metadata's
     `updated-dependencies-json` is non-empty and contains no
     `version-update:semver-major`. This covers groups and Nix and Actions SHA
     bumps the same way. It never lets a major through, and it fails closed when
     the metadata can't be parsed. (Revised 2026-10-21; the earlier draft listed
     patch/minor/group/ecosystem cases separately.)
   - **Superseded 2026-10-22.** That condition failed open. Grouped uv security
     updates report `update-type: null`, and the JSON has no `semver-major`
     string, so pymdown-symbolic-snippets#2 (pymdown-extensions 10 → 11)
     auto-merged. The condition is now: `update-type` is `semver-patch` or
     `semver-minor`, or `package-ecosystem` is `nix` (SHA inputs with no
     version). Grouped uv updates with a null `update-type` are left to the
     backlog agent. Status 2026-10-29: by the time the agent reaches such a PR
     its checks have finished, so its `gh pr merge --auto --squash` merges at
     once, and the auto mode classifier can refuse that as "Merge Without
     Review". It refused text2ics#18 (opentelemetry-api, grouped uv) while it
     allowed text2ics#19 in the same run. Until the owner adds a permission rule
     for that command, these PRs end blocked and wait for a manual merge; the
     owner merged text2ics#18 at 07:25 UTC.
   - The owner reviews and merges these 6 PRs.
4. **Kick PRs that predate the workflow:** comment `@dependabot rebase` on those
   PRs (e.g. bank-focus), so the workflow runs on them.

Phase 0 must be finished before Phase 1 is scheduled.

Status as of 2026-10-23: **Phase 0 is done.**

- **Steps 1–2 (2026-10-20).** 68 PRs were closed and 6 repos are archived. While
  wifi-qr-generator was unarchived, Dependabot opened 10 new PRs; those were
  closed in a second short window. Lesson: keep the unarchive window as short as
  possible.
- **Step 3 (2026-10-22 13:37 UTC).** All 12 PRs are merged: the first workflow
  PR in each of the 6 repos, plus the fail-open fix (Canvas-Code-Correction#206,
  homelab#55, jakob1379.github.io#44, text2ics#17, pymdown-symbolic-snippets#4,
  bank-focus#15). This was before Phase 1's first run (2026-10-22 19:53 UTC).
- **Step 4 (no rebase comments needed).** The PRs that predated the workflow
  were handed to Phase 1 instead of being rebased: bank-focus#8 and #9, and
  Canvas-Code-Correction#205 after its fix-main. All three are merged, and the 6
  repos have no open Dependabot PRs.

## Phase 1: hourly agent

Status as of 2026-10-27: **Phase 1's goal is met.** Across the 43 in-scope repos
there are 0 open Dependabot PRs, 0 open Dependabot alerts (down from 33 and
141), 0 open `needs-review` PRs and an empty ledger. Every repo with CI has a
green or pending default branch. The hourly agent keeps running to handle new
Dependabot PRs and alerts. The 7 open PRs left are the owner's or contributors'
own (Canvas-Code-Correction#152–154, nix-config#115 and #123, homelab#38,
name-ranking#4), so they belong to Phase 2. On 2026-10-28 the owner decided that
nix checks may run outside the sandbox (see Network below). Status 2026-10-31
23:10 UTC: the ledger's one entry, ai-job-search's 4 high zod alerts
(GHSA-mrhx-c7xc-m3w5, #1-#4), ended done with ai-job-search#34 in the review
lane (zod ^3.23.0 to ^4.6.6 in 4 CLIs, test assertions updated), the only open
`needs-review` PR. The repo has no ruleset and no lockfile. On the PR's head
b2b378a, `CI` run 41251209577 has `Dependency review` and all 4 touched CLIs'
`bun run typecheck` red (TS2339/TS2749 on `Response`, `URL` and `Headers`); `CI`
last ran on `master` on 2026-09-21, green. Status 2026-11-01 09:30 UTC: the
owner merged ai-job-search#34 at b2b378a at 09:22 UTC, which fixed alerts #1-#4
and resolved the ledger entry. `CI` run 41288589324 on the merge commit f5e3824
is red: all 4 `CLI checks` jobs. bank-focus#16 (`dependabot/fetch-metadata` 2 to
3 in its auto-merge workflow) merged through the auto-merge lane as a green
Dependabot major. There are 0 open `needs-review` PRs and the ledger has no
blocked entries. Status 2026-11-01 15:50 UTC: postmodern-python#60
(`actions/setup-python` 7.0.0 to 7.1.0 in `test-template.yml`) merged through
the auto-merge lane at 15:42 UTC. Its own `Dependabot auto-merge` workflow had
enabled auto-merge at 09:25:31, and `github-actions` disabled it at 09:25:48, 3
s after the required `pytest` passed, so the PR sat green and unmerged until the
agent's `gh pr merge --auto --squash`. The likely cause is that the workflow's
`GITHUB_TOKEN` can't merge a change to a workflow file; this is unconfirmed. 0
open `needs-review` PRs, no blocked entries. Status 2026-11-02 06:30 UTC:
waytorandr is not one of the Phase 0 repos, and its `Dependabot auto-merge`
workflow still has the old condition (`update-type` semver-patch or semver-minor
only), so every Nix and Actions SHA bump there waits for the agent; #121-#124
(nixpkgs, rust-overlay, crane, git-hooks) are queued. Its ruleset requires
`check`. waytorandr#118 (flake-utils SHA) merged through the auto-merge lane at
06:13 UTC. #119 (`Swatinem/rust-cache` SHA) and #120
(`actions/download-artifact` 8.0.1 to 8.0.2, `ci.yml`) are green, but the
classifier refused `gh pr merge --auto --squash` on both, so they are blocked
with `agent:blocked` until the owner merges them. #120 repeats
postmodern-python#60: the workflow enabled auto-merge at 23:26:18, `check`
passed at 23:32:35, and `github-actions` disabled it at 23:33:08. Both PRs edit
a workflow file, which supports the `GITHUB_TOKEN` explanation; it is still
unconfirmed. 0 open `needs-review` PRs, 2 blocked entries. Status 2026-11-02
07:10 UTC: the owner merged waytorandr#119 and #120 at 06:32 UTC and #121-#124
at 06:33 UTC. The ledger is empty: no blocked entries, and 0 open `needs-review`
PRs. waytorandr's `Dependabot auto-merge` workflow still has the old
patch-or-minor condition, so its next Nix and Actions SHA bumps will wait for
the agent again. Status 2026-11-02 14:30 UTC: Canvas-Code-Correction#219 (python
group, 11 updates) was red on `test` because uv downgraded prefect from main's
3.9.1.dev4 to 3.8.8 to fit fastapi 0.162.0. The child's e8889a0 raised the floor
to `prefect[docker]>=3.9.1`, which also kept fastapi at 0.150.0. The repo's
Dependabot workflow had enabled auto-merge at 13:12 UTC, so the PR merged at
14:16:55 UTC, 84 s after the push, before the child chose a lane; the commit
touched only `pyproject.toml` dependencies and `uv.lock`, so the auto-merge lane
applied anyway. Every check on the merge commit c068652 is green. 0 open
`needs-review` PRs, no blocked entries. Status 2026-11-03 06:45 UTC:
jakob1379.github.io#46 (dnspython 2.8.0 to 2.9.0 in the uv group, `uv.lock`
only) fixed high alert #27 (GHSA-45c3-73f7-pv4m). Its `Dependabot auto-merge`
run was green but skipped `Enable auto-merge`, as Phase 0 step 3 expects for
grouped uv updates, so the PR sat green until the agent's
`gh pr merge --auto --squash` merged it at 06:40 UTC at e25fdb8. 0 open
`needs-review` PRs, no blocked entries. Status 2026-11-04 05:00 UTC:
nix-config's high zod alert #1 (GHSA-mrhx-c7xc-m3w5, `< 4.6.6`, on
`dotfiles/vicinae/nix-find/package-lock.json`) ended done with nix-config#145 in
the review lane, head 14374a3. zod is transitive through `@vicinae/api`
`^4.0.17`, so the PR changes only the lockfile: zod 4.5.4 to 4.6.6, and
`@types/react` 19.0.10 to the 19.1.17 that `package.json` pins, a drift on
`main` that `npm ci` rejects as out of sync. The repo has no ruleset, and its
one workflow, `nix-cache.yml`, ran nothing on the PR's head. 1 open
`needs-review` PR, no blocked entries, so the Phase 2 checks are no longer all
met. Status 2026-11-04 06:00 UTC: the owner merged nix-config#145 at 14374a3 at
05:08:55 UTC (merge commit d8ce323), which fixed alert #1 and resolved the
ledger entry. `Nix Cache` is red on d8ce323, as on every `main` push since at
least 2026-10-29 (f0d4f4f); no rule on `main` requires a check, so it isn't
counted as a red main. 0 open `needs-review` PRs, no blocked entries, and
Linear's `whoami` returns workspace Jgalabs, so all 6 Phase 2 checks are met
again. Status 2026-11-07 15:00 UTC: opigen's two Dependabot flake-input bumps
ended done in the review lane: #23 (git-hooks `1ba1dbf` to `204b697`, head
ed84604) and #24 (nixpkgs `31ecbac` to `1d06008`, head e825cc2), both
`flake.lock` only, labelled `needs-review` with a review requested from the
owner, and no commits added. opigen has no ruleset, and its one workflow,
`release-container.yml`, runs only on tag pushes, so the children ran its `test`
job locally: `nix flake check` and the `nix build` of the `opigen-backup` and
`ruff` checks, green on both; #24 also built the `publish` job's
`.#dockerImage`, green. 2 open `needs-review` PRs, no blocked entries, so the
Phase 2 checks are no longer all met. Status 2026-11-09 05:45 UTC: the owner
merged opigen#23 at ed84604 at 05:30:43 UTC (merge commit 2481974) and #24 at
e825cc2 at 05:30:56 UTC (merge commit a73b08b), which resolved both ledger
entries. At `collect` there were 0 Dependabot PRs, 0 alerts, 0 `needs-review`
PRs, 0 blocked entries and 0 red mains (3 pending), and Linear's `whoami`
returns workspace Jgalabs, so all 6 Phase 2 checks are met again. Status
2026-11-10 07:15 UTC: rich-card#49 (typer 0.27.3 to 0.28.0, `uv.lock` only, head
1b11b50) ended done in the review lane: labelled `needs-review`, a review
requested from the owner, no commits added. rich-card has no ruleset, so
`has_ci` is false, but its `CI` workflow runs on PRs: `test` is green and `nix`
is red, as on `main`, where the child reports the toml-sort-fix pre-commit hook
wanting to reformat `pyproject.toml`'s inline `authors` table. `CI` last ran on
`main` at #43 (7179177, 2026-10-27, `nix` red); #50 was merged by
`app/github-actions`, which starts no push workflows. The PR's `auto-merge` job
is red because the repo's `allow_auto_merge` is off. 1 open `needs-review` PR,
no blocked entries, so the Phase 2 checks are not all met. Status 2026-11-10
10:40 UTC: the owner fixed rich-card's `main` with #51 (toml-sort spacing in
`pyproject.toml`, merge commit f076c1c at 10:30:53 UTC; its push `CI` run is
green), then commented `@dependabot rebase` on #49. On the rebased head bbc4716
the `Dependabot auto-merge` job's `gh pr merge --auto --squash` merged #49
directly (merge commit 190d1d3 at 10:32:45 UTC, by `app/github-actions`), before
that head's `CI` run ended green at 10:33:13 UTC. `allow_auto_merge` is still
off. That resolved the ledger entry. 0 open `needs-review` PRs, no blocked
entries and 0 red mains (3 pending) at `plan`. Status 2026-11-13 17:45 UTC:
Canvas-Code-Correction#224 (soupsieve 2.9 to 4.0, a Dependabot major, `uv.lock`
only, head a1da525) ended done in the auto-merge lane: `test` and
`SonarCloud Code Analysis` were green on the head, and it merged at 17:38:54 UTC
(merge commit adb3e00). That fixes soupsieve alerts #120 and #121 on `main`;
both were still open at 17:45 UTC, waiting for the dependency graph's rescan.
`test` is red on adb3e00, but not because of the bump: `uv audit` now reports
GHSA-mf5v-w3w3-f6cg (medium, opentelemetry-api `<= 1.45.1`, fixed in 1.45.2,
transitive), alert #122, created at 17:40:02 UTC. The previous `main`, 11d09e5,
also locks 1.45.1. The PR's `test` passed at 14:59 UTC, before that advisory
existed. `Docker image CI` is red there too, with `Password required` at
`docker/login-action`, as on every `main` push since 2026-10-26; it isn't
required. 0 open `needs-review` PRs and no blocked entries. Status 2026-11-13
18:50 UTC: the alert child opened Canvas-Code-Correction#226 (opentelemetry-api
1.45.1 to 1.45.2, head 30df3ce) in the auto-merge lane, and it merged at
18:42:08 UTC (merge commit f5bf8b4). Alerts #120, #121 and #122 are fixed, so
the repo has no open alerts. `test` and `SonarCloud Code Analysis` are green on
f5bf8b4, so the fix-main child in the same run found `main` green and opened
nothing; `Docker image CI` is still red there. #225 (soupsieve 4.0 to 4.1) was
held this run: its `test` ran red before #226, and auto-merge is on. 0 open
`needs-review` PRs, no blocked entries. Status 2026-11-14 07:20 UTC: the #225
child found its red `test` was the opentelemetry advisory fixed by #226, not the
bump, and commented `@dependabot rebase` at 07:19:20 UTC; auto-merge was already
on. At 07:20 UTC Dependabot had not rebased yet: the head is still bcd868b, with
`test` red, and the PR is open. 0 open `needs-review` PRs, no blocked entries.
Status 2026-11-14 08:25 UTC: jakob1379.github.io#47 (dnspython 2.9.0 to 2.9.2,
`uv.lock` only, head 4c41b02) for high alert #28 (GHSA-vvf4-9x63-8xvv,
`< 2.9.2`) ended done in the auto-merge lane: `test`, the one required check,
was green on the head, and it merged at 08:23:12 UTC (merge commit ac54860).
Alert #28 was still open at 08:24 UTC, waiting for the dependency graph's
rescan, and `Zensical test and deploy` was still running on ac54860.
Canvas-Code-Correction#225 is still at bcd868b, not rebased an hour after the
`@dependabot rebase` comment. 0 open `needs-review` PRs, no blocked entries.
Status 2026-11-14 09:20 UTC: alert #28 is fixed (08:24:17 UTC), so `plan`
resolved its key, and `test` and `deploy` are green on ac54860.
Canvas-Code-Correction#225 is still at bcd868b with `test` red, two hours after
the `@dependabot rebase` comment, and Dependabot never reacted to it. Its ledger
entry is done, so `plan` doesn't dispatch it again; it waits for the owner. 0
open `needs-review` PRs, no blocked entries. Status 2026-11-14 10:20 UTC: `plan`
now blocks a done PR key whose PR is still red 2h after its child finished
(cfb8b58), and this run marked Canvas-Code-Correction#225 blocked with "still
red 2h after agent finished". It is still at bcd868b with `test` red, mergeable,
auto-merge on, and Dependabot hasn't rebased it since the 07:19:20 UTC comment.
Owner action: rebase it onto `main` (f5bf8b4, green `test`). `main`'s only red
run is `Docker image CI`, which isn't required. 0 open `needs-review` PRs, 1
blocked entry. Status 2026-11-14 19:00 UTC: opigen now has CI. The owner added
`ci.yml` (#25, 6bdd445, on PRs and pushes to `main`) and the active `sane main`
ruleset on 2026-11-09, which requires `Test pipeline`, so `has_ci` is true.
opigen#26 (nixpkgs `1d06008` to `f4a03c0`, `flake.lock` only, head e253d0c)
ended done in the auto-merge lane: `Test pipeline` was green on the head, and
the child's `gh pr merge --auto --squash` merged it at once at 18:59:19 UTC
(merge commit 65a6114); the classifier didn't refuse it. `CI` was still running
on 65a6114 at 19:00 UTC. Canvas-Code-Correction#225 is still open at bcd868b. 0
open `needs-review` PRs, 1 blocked entry. Status 2026-11-15 07:30 UTC:
`Test pipeline` is green on opigen's merge commit 65a6114, and `plan` resolved
the opigen#26 key. Canvas-Code-Correction#225 is unchanged since 2026-11-14
07:19 UTC: bcd868b, `test` red, mergeable, auto-merge on, and still blocked on
the owner's rebase. It is the only open Dependabot PR. 0 open `needs-review`
PRs, 1 blocked entry. Status 2026-11-21 17:05 UTC: the owner updated
Canvas-Code-Correction#225's branch (0cb6dfc, 16:32:25 UTC on 2026-11-15), and
its Dependabot auto-merge merged it at 16:33:30 UTC (merge commit 4e50171),
which resolved the blocked entry. opigen#27 (nixpkgs `f4a03c0` to `0490633`,
`flake.lock` only, head 7f738b5) ended done in the auto-merge lane:
`Test pipeline` was green on the head, and the child's
`gh pr merge --auto --squash` merged it at once at 17:00:10 UTC (merge commit
f4d3820); the classifier didn't refuse it. `CI` is green on f4d3820. 0 open
`needs-review` PRs, no blocked entries. Status 2026-11-21 18:00 UTC: `plan`
resolved the opigen#27 key, and the ledger has no tasks. There are 0 open
Dependabot PRs across the owner's repos, 0 open `needs-review` PRs, no blocked
entries, and 0 red mains (3 pending) at `plan`.

### Runtime

- A T3 scheduled task, `{"type":"interval","everyMs":3600000}`. Each run starts
  a new thread in the `random_backlog-agent` T3 project, whose root is the fixed
  git worktree `/home/jsg/Documents/jsg/random_backlog-agent` on
  `feat/backlog-agent`, outside T3's worktree lifecycle. The task's workspace is
  "Use a specific checkout" with that path; otherwise every run gets a new T3
  worktree and the PROMPT.md guard stops it. Its gitignored
  `.claude/settings.local.json` holds the agent's allow rules, so every run and
  its children get them. Nothing lives in `random`'s main checkout. The
  dispatcher may fix its own rules, prompts and docs there, committing and
  pushing a backup of the branch (PROMPT.md step 6). The prompt is: "Read and
  follow `<dir>/PROMPT.md` exactly." A run can only read the children it started
  itself, so each thread reconciles its own children when they finish. Later
  runs only take over overdue ones.
- Files live in a new `backlog-agent/` directory next to `daily-briefing/`:
  `PROMPT.md`, a ledger, and any helper script.
- GitHub credentials (since replaced by the agent's own GitHub App, ADR 0005): a
  fine-grained PAT at `~/.config/backlog-agent/gh-token`, owner `jakob1379`, all
  repositories. Permissions:
  - Contents: read and write
  - Pull requests: read and write
  - Workflows: read and write
  - Issues: read and write
  - Actions: read
  - Commit statuses: read
  - Dependabot alerts: read
  - Metadata: read

  **No** Administration. It has been verified to work inside the sandbox:
  `export GH_TOKEN=$(cat …)` makes `gh` skip the keyring, which the sandbox
  can't reach. Git pushes must also use this token, e.g. by passing
  `-c credential.helper='!gh auth git-credential'` on the command line; the
  sandbox can't write `~/.gitconfig`.

- Network: api.github.com and github.com, plus whatever package registries a
  relock needs.

### Each hourly run (the dispatcher)

1. **Reconcile.** For every task in the ledger marked running, check its outcome
   (`task_status`) and record done, blocked or failed.
2. **Collect candidates** across the in-scope repos:
   - open Dependabot alerts
   - open Dependabot PRs and their required-check state
   - the default branch's state for each repo
3. **Drop** anything that:
   - is already running
   - has a ledger entry marked blocked
   - is auto-merge-eligible and green (auto-merge handles it)
   - is a Dependabot PR in a no-CI repo
4. **Derive the "fix main" tasks.** If a repo's default branch is red, create
   one "fix main" task for it, and hold that repo's Dependabot-PR tasks until
   main is green. Alert tasks still run; see the hold rule.
5. **Rank:**
   1. critical and high alerts
   2. "fix main" tasks blocking those alerts
   3. medium and low alerts
   4. red or stuck Dependabot PRs, oldest first
   5. majors
6. **Dispatch** the top tasks until **3** tasks are running in total (a cap on
   concurrent tasks, not only on new ones per hour). **Hard cap: 100 child runs
   per calendar day** (Europe/Copenhagen time). Retries count toward the cap.
   When the cap is reached, the dispatcher starts nothing new until midnight. It
   says so once in that day's summary. Each task gets its own child agent via
   `delegate_task`: provider `claudeAgent`, model `claude-opus-5-5`, effort
   `high`, one task per agent. Record the task ID, the key (`owner/repo#pr`,
   `owner/repo:GHSA-…`, `owner/repo:fix-main`, `owner/repo:add-ci`) and the
   start time in the ledger.
7. **Report.** Post a short summary in this thread **only if something
   changed**: tasks started, merged, blocked or needing the owner, and any
   admin-only steps queued for them. Silent hours stay silent.

### Child agent rules (one task each)

- Clone the target repo into a fresh per-task directory, `work/<key>` in the
  runtime worktree (see Designer's calls). Never work in the owner's local
  checkouts.
- Commits follow Conventional Commits, e.g.
  `fix(deps): bump urllib3 to 2.5.0 (GHSA-xxxx)` or `ci: …`.
- **Red Dependabot PR (Q4):** read the failing run's logs (Actions read) and
  push the fix commits onto the Dependabot branch. After that, Dependabot stops
  rebasing that PR, so the agent owns it.
  - If the fix touches only manifests, lockfiles or CI config: enable auto-merge
    (`gh pr merge --auto --squash`).
  - If the fix touches source code: no auto-merge. Add the `needs-review` label
    and request a review from `jakob1379`.
- **Major bump PR (Q3):** same as above. A major never gets auto-merge from the
  workflow, but the agent may enable it if the Q4 manifest-only rule holds and
  CI is green.
- **Alert with no PR (Q5), best practice:**
  - Target the alert's `first_patched_version`, i.e. the smallest version that
    fixes it. If that crosses a major, treat the change as source-touching:
    `needs-review`.
  - For transitive dependencies, first upgrade the direct dependency that pulls
    it in. Use an ecosystem override only when that parent has no fixed release:
    npm `overrides`, pnpm `pnpm.overrides`, yarn `resolutions`, uv
    `constraint-dependencies`/`override-dependencies`, a Nix input bump. When
    adding an override, leave a one-line comment in the manifest explaining why
    it's there and when to remove it.
  - Regenerate the lockfile with the repo's own tool. Never hand-edit lockfiles.
  - Open one PR per package per repo, covering every alert for that package. The
    PR body lists the GHSA/CVE IDs, severity, the vulnerable range and the fixed
    version.
  - Never dismiss an alert. If there's no patched version, or the dependency
    looks unused or dev-only, report it in the summary with a suggested
    dismissal reason for the owner. Mark it blocked in the ledger so it isn't
    retried every hour.
  - The alert closes on its own when the fix reaches the default branch. When
    the default branch is already fixed and the alert is still open (11 times by
    2026-10-24: pacify pillow, tornado, urllib3, certifi and pygments, br18
    idna, crawlee, multidict and filelock, brobizz-usage anyio,
    pymdown-symbolic-snippets pygments; my-job-search zod was stale on 5 of 6
    manifests), the child opens no PR and reports it blocked with `inaccurate`
    as the suggested reason. On 2026-10-24 certifi, pygments, zod and filelock
    were each fixed by a Dependabot PR in that same run's `resolved` list
    (pacify#7, my-job-search#5, br18#10) before Dependabot rescanned. Rescans
    lag by 40 minutes or much longer: pacify#6 and #7 merged at 13:18 UTC, and
    every pacify alert closed at 13:58, two minutes into the pygments child's
    run, but br18#10 (filelock 4.2.1, merged 13:17) and
    pymdown-symbolic-snippets#5 (pygments 2.21.0, merged 13:18 by the owner)
    left br18 alerts #15-#17 and pymdown-symbolic-snippets alert #2 open at
    14:58. pymdown-symbolic-snippets #2 closed at 17:28 (4h10m), brobizz-usage's
    certifi alert #7 at 18:04, 1h49m after brobizz-usage#4 merged, and br18
    #15-#17 were still open at 18:58 (5h41m). A done or blocked ledger entry
    also hides every later advisory for its package while the key stays present:
    pacify's pillow 13.0.0, tornado 6.5.8/6.5.9 and urllib3 2.8.0 alerts
    appeared on 2026-10-23 14:26, after those children finished at 08:56, and
    were never worked; pacify#6 fixed them. Since then `plan` drops a done or
    blocked alert entry when any of its open alerts was created after the
    entry's child started, so the key runs again from attempt 1. A fix released
    later does not change that date, so an entry blocked because no patched
    version existed used to stay blocked. Since 2026-12-30 the entry keeps the
    advisories that had no patched version in `unpatched`, and `plan` also drops
    it once one of them has a patched version in all its open alerts. Three
    entries wait like that: pacify's bleach and pillow, and
    Canvas-Code-Correction's orjson, which has a critical alert.
- **Fix main (Q6):** make the default branch's required checks pass, using the
  same manifest-only versus source rule. (As of 2026-10-21,
  Canvas-Code-Correction's main is red on the required
  `SonarCloud Code Analysis` check, while `test` is green on main and red on all
  13 Dependabot PRs.) Status 2026-10-25: its fix-main child opened
  Canvas-Code-Correction#207, merged 2026-10-23 08:31 UTC, but
  `SonarCloud Code Analysis` still fails on every `main` commit since, last on
  ab037f1 (#205), with "Quality Gate failed: 2 Security Hotspots" on new code;
  `test` is green there. `plan` marked the key blocked 48h after the child
  finished. Status 2026-10-26: the owner's fix/sonar-security-hotspots PR,
  Canvas-Code-Correction#208, merged at 13:02 UTC, and both required checks have
  been green on every `main` commit since; the fix-main ledger entry is gone.
  Phase 1 then merged #209, #211 and #215 through the auto-merge lane, and the
  repo has no open Dependabot PRs.
- **Add minimal CI (Q16):** only pacify, br18 and brobizz-usage. Open a PR
  adding one workflow that runs the repo's existing build/test command (e.g.
  `nix flake check`, `uv run pytest`). Label it `needs-review`. The ruleset and
  `allow_auto_merge` setup needs admin rights, so it goes into the summary as an
  admin step for the owner. Merging the CI PR doesn't give the repo `has_ci`;
  only the ruleset does, so until then the add-CI task keeps coming back, and a
  child that finds `backlog-agent/add-ci` already merged opens nothing and ends
  blocked with the admin step. Status 2026-10-24: pacify#5, br18#2 and
  brobizz-usage#2 are merged, and the owner finished the admin step in all
  three, aligning them with the Phase 0 repos: CodeQL default setup (`actions`,
  `python`), `allow_auto_merge`, and a `sane main` ruleset (no deletion, no
  force-push, admin bypass, CodeQL `code_scanning` at errors / high_or_higher)
  requiring `test` (brobizz-usage), `flutter` and `python` (pacify), or
  `build-docs` (br18). pacify already had the Dependabot auto-merge workflow;
  brobizz-usage#5 and br18#11 added it to the other two (merged 2026-10-24 17:11
  and 18:52 UTC). br18's `CI` has failed on all 8 `main` runs since it landed
  (2026-10-23, last at 2026-10-25 05:01 UTC, run 40164035024), each in the
  `build-docs.sh` step; the earlier runs failed in its lychee link check. The
  last is the owner's br18#13 ("fix: make lychee, nix fmt and nix flake check
  pass"), so main stays red after it. br18#10's child called that external link
  rot; the fix-main child read run 40097517374 and found 1,318 broken internal
  links and anchors in the cloned site plus 415 external errors (1,733 in all),
  and ended blocked on 2026-10-24. The owner chooses: fix the converter's links
  and re-crawl, or narrow what lychee checks; and for the external errors, an
  exclude list, a separate non-required external-links job, or removing the dead
  links. Status 2026-10-27: the owner's merge commit 76c74ec ("merge: code
  review fixes for spec #14") turned `build-docs` green on `main` (run
  40399358398, 2026-10-26 20:51 UTC), and the ledger has no br18 fix-main entry
  left, so `plan` no longer holds br18's Dependabot-PR tasks.
- **Gave up:** label the PR `agent:blocked`, if there is one, with a one-comment
  reason, and record blocked in the ledger. The dispatcher won't retry blocked
  items. Unblocking is done by hand: remove the label or clear the ledger entry.
- Never merge directly, never force-push branches that aren't Dependabot's,
  never touch archived repos, never change repo settings.

## Phase 2 (later, needs Linear auth)

Linear becomes the place where the owner's human backlog is prioritized. Only
items that need a human go there: `needs-review` PRs, blocked items, admin
steps, and GitHub issues. Bot PRs don't. Status 2026-11-02: the claude.ai Linear
connector is authenticated (workspace Jgalabs); `linear-server` still isn't, and
isn't needed. Phase 2 has no design yet. Status 2026-11-03 07:50 UTC: all 6
checks before Phase 2 on the run board are met for the first time. At `collect`
there were 0 Dependabot PRs, 0 alerts, 0 `needs-review` PRs, 0 blocked entries
and 0 red mains (2 pending), and Linear's `whoami` returns workspace Jgalabs.
Phase 2 is unblocked but has no design, so it waits on the owner. Status
2026-11-21: Phase 2 is specced as backlog triage in
`2026-11-21-backlog-agent-design.md`, which drops the phases, and broken into
tickets in `../plans/2026-11-21-backlog-triage-tickets.md`. None of it is built
yet.

## Decided by the owner

- The agent never merges green PRs; GitHub auto-merge does that. The agent
  handles only red or stuck PRs, alerts with no PR, the "fix main" tasks, and
  the Q16 CI tasks.
- Auto-merge is set up once (Phase 0), and only in repos whose ruleset has
  required checks.
- Major bumps never auto-merge through the workflow.
- Q4: the manifest-only vs source rule, plus requesting the owner as reviewer.
- Q5: follow best practices for alerts with no PR (made concrete above). Never
  dismiss.
- A red default branch becomes one "fix main" task that blocks that repo's other
  tasks.
- One child agent per task, Opus 5.5 high, at most 3 running.
- Within a run, children run one at a time (owner, 2026-10-23). Each child ends
  with a `HANDOFF:` block, and the dispatcher passes every block collected so
  far in the run to the next child. Overlapping runs can still have 3 tasks
  claimed in total. When the run has something to report, a final steward agent
  (`backlog-agent/STEWARD.md`) audits the spec, the plan and the prompts against
  GitHub, the ledger and the handoffs. It fixes stale docs itself, and only
  names any `backlog.py` fix it finds.
- Priority order as listed in the dispatcher.
- Phase 1 is GitHub only. Phase 2 uses Linear, and only for items that need a
  human.
- Runs as an hourly T3 task, one new thread per run, inside its own
  `random_backlog-agent` worktree, which it maintains itself. It only reports
  when something changed.
- Fine-grained PAT, not classic.
- Phase 0 workflow fix in the 6 repos.
- "Green" means the required checks in the ruleset passed.
- Minimal CI only for pacify, br18 and brobizz-usage.
- Archive Smukfestify. Close the open PRs in archived repos.
- Archived repos are ignored. Inactive repos are in scope. CI setup in general
  comes later.

## Facts checked after the builder review (2026-10-20)

- **Org repos:** the only non-archived org repos are Hofleverandorerne (2) and
  NaySten-Labs (1). None has open Dependabot PRs or alerts. Phase 1 is therefore
  limited to `jakob1379`, and the single PAT is enough. If an org repo gets work
  later, that org gets its own token. jga-streamlit-apps/wifi-qr-generator is
  archived and is handled in Phase 0 under the owner's login.
- `allow_auto_merge` is true in all 6 workflow repos. It was false in pacify,
  br18 and brobizz-usage until the Q16 admin step enabled it there (2026-10-24).
- No ruleset in these 9 repos requires an approving review. homelab has a
  `pull_request` rule with 0 required approvals. So "manifest-only, no human"
  can merge, and the owner can merge their own `needs-review` PRs.
- Every other repo with Dependabot PRs or alerts has no CI, so it's out of scope
  for auto-merge until the later CI project.

## Designer's calls (check these)

- The reviewer request (Q4) only goes on `needs-review` PRs, not on PRs that
  will auto-merge minutes later, to avoid inbox noise. GitHub rejects review
  requests from a PR's own author. Agent-opened PRs are authored by `jakob1379`
  through the PAT, so on those the owner is set as **assignee** instead, plus
  the `needs-review` label.
- Each child clones into the gitignored `work/<key>` of the runtime worktree,
  which `finish` deletes, rather than using T3 worktree isolation. T3 worktrees
  are worktrees of _this_ repo, not of the target repo.
- Durable state is a ledger file plus GitHub labels, not anything in
  conversation memory. Runs overlap. Each task in progress has a lockfile
  `work/<slug>.lock` naming the thread and task working on it, next to the
  child's working directory `work/<slug>/`. `plan` creates lockfiles for what it
  dispatches and skips tasks that have one; `finish` deletes the lockfile and
  directory; `plan` deletes any lockfile older than 6h, with its directory, and
  any work directory that has no lockfile. Every ledger read-modify-write holds
  an `flock` on `ledger.lock`, which the kernel releases when a process dies.
- The cap is 3 _concurrent_ tasks, so tasks that run long can't pile up.
- **Retries:** a task that fails (crash, timeout, flaky relock) is retried at
  most once. A second failure marks it blocked.
- **"Stuck" PR** means one of:
  - mergeable state is CONFLICTING
  - auto-merge is enabled and the required checks are green, but the PR hasn't
    merged within 2 hours
  - the PR predates the workflow and is still unprocessed after Phase 0
- **No audit ignores.** Adding an ignore or allowlist entry to `uv audit`,
  `npm audit` or similar counts as dismissing an alert, so the owner decides. If
  "fix main" can't get to green because a vulnerability has no patched version,
  the task is blocked. The summary names the specific advisories the owner needs
  to rule on.
- **Hold rule:** while a repo's "fix main" task is running or waiting on review,
  that repo's alert tasks still run. Their PRs just won't auto-merge until main
  is green. Only the repo's Dependabot-PR tasks are held. This keeps critical
  alerts from being frozen behind a slow "fix main".
- **Network:** children run in auto mode and declare the registry hosts per
  command (`allowed_domains`): pypi.org, files.pythonhosted.org,
  registry.npmjs.org, cache.nixos.org, github.com, api.github.com,
  objects.githubusercontent.com, plus whatever the repo's lockfile names. The
  sandbox can't reach the nix daemon: on 2026-10-24 three children
  (t3code-flake#19, rich-card#29 and #35) ran `nix flake check`/`nix build` with
  the sandbox disabled before any rule allowed it. On 2026-10-28 the owner
  allowed it for this agent: `nix` commands that build or check the repo may run
  outside the sandbox, from the child's `work/<slug>/` checkout. Every other
  command stays in the sandbox.

## Planning changes (2026-10-21)

- **Alert task key:** `owner/repo:dep:<ecosystem>:<package>`, since one task
  covers every alert for that package.
- **Needs-review cap:** while 5 or more open PRs carry `needs-review`, the
  dispatcher starts no task in a no-CI repo and no add-CI task. Those can only
  end in `needs-review`, and without the cap about 141 alerts would bury the
  owner. Each such task, running or dispatched, takes one of the 5 places, so
  one `plan` can't overshoot the cap (on 2026-10-24 a single yes/no gate let it
  go from 4 open to 7).
- **Tiers:**
  1. critical/high alerts, plus Dependabot PRs that cover one
  2. fix-main in a repo with a critical/high alert
  3. medium/low alerts
  4. other fix-main
  5. red/stuck non-major PRs, oldest first
  6. major PRs
  7. add-CI
- **Lane rule tightened (from the final review):** the agent's own commits may
  auto-merge only when they change dependency declarations and lockfiles. Edits
  to workflows, scripts, or test/lint/coverage/audit config always go to review,
  because a PR's workflow edit can weaken the very check that gates its
  auto-merge. Green Dependabot majors may still auto-merge (Q3).
- **No-CI Dependabot PRs are tasks (owner, 2026-10-21: "fix everything over
  time"):** every open Dependabot PR in a repo without required checks is worked
  once: the child builds and tests it locally, fixes what fails, and puts it in
  the review lane. So alerts covered by such PRs get worked too, paced by the
  needs-review cap.
- **Admin bypass (owner, 2026-10-21):** some rulesets let admins bypass required
  checks, and the agent's token is the owner's. The child never passes
  `--admin`, and enables auto-merge only after it has seen every required check
  green itself.
- **Runtime:** branch `feat/backlog-agent` in its T3 worktree, never `main`. The
  branch is never merged into `main`, and the worktree stays while the schedule
  exists.

## Left to the builder

- Ledger format and location inside `backlog-agent/`.
- Exactly how candidates are collected (GraphQL vs REST) and how it's paced.
- Summary wording and format.
- How to detect "touches only manifests, lockfiles or CI config" for each
  ecosystem.
