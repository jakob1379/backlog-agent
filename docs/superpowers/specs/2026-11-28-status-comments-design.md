# Status comments

## Intent

Each issue or pull request a child works on gets one comment that the agent
edits in place, like CodeRabbit and cubic do. It shows which scrubber is on the
thread, its state as the animated README robot, what the owner must do next, how
far the card has come, and the latest report. One comment that changes instead
of many new ones keeps threads quiet and makes "what is going on here?"
answerable at a glance.

## Goals

- One status comment per thread, created on the first run, edited after.
- The robot and state come from `docs/readme/generate.py`, so the README art and
  the comments stay one set.
- The review verdict moves into the status comment, which removes up to three
  comments per pull request.

## Non-goals

- Status for tasks without a thread (`alert`, `fix-main`, `add-ci`, `scan`).
  Their pull requests get one once a review run or a later task touches them.
- Progress inside a run. The comment changes when a run starts and ends.
- Linear. The card already shows its lane.

## Anti-goals

- No rule may read the status comment as input, apart from the review run
  reading its own `**Feedback read to:**` line. Its text is the agent's, posted
  as the agent's App, so it never counts as the owner's word.
- The plan stays its own comment that is never edited. The owner approves that
  exact text and `build` builds it.
- A failed GitHub call never fails `start`, `finish` or `land`. The ledger is
  the record; the comment is a view of it.

## Approaches

1. **`backlog.py` writes the comment, children hand it a report file.** Picked.
   The state, progress line, "Your move" and history are decided by code that
   has tests, and the model only writes prose it already writes.
2. Children post and edit the comment themselves. Finer progress, but every
   child spends turns on it and the format drifts.
3. `backlog.py` alone, from the `RESULT` line. Too little to fill the details.

## Design

**Marker.** The comment starts with `<!-- backlog-agent:status -->`
(`STATUS_MARKER`). It does not start with `AGENT_MARKER`. `collect` leaves it
out of an issue's comments, so it never counts as an answer to the owner, and
the child's `jq` filters leave it out of what a run reads.

**Thread for a key.**

| Key                   | Thread    | Scrubber | Progress line                             |
| --------------------- | --------- | -------- | ----------------------------------------- |
| `repo#N:triage`       | issue `N` | Probe    | Triage → Approval → Build → Review → Land |
| `repo#N:build`        | issue `N` | Rivet    | same                                      |
| `repo#N:review`       | PR `N`    | Rivet    | Build → Review → Land                     |
| `repo#N` (dependency) | PR `N`    | Patch    | Update → Review → Land                    |
| anything else         | none      |          |                                           |

**State.** `running` → working. `needs-approval`, `needs-repro`,
`unable-to-fix`, `no-land`, `land` → waiting on the owner (a `land` verdict
reads "lands no sooner than <finished + LAND_DELAY> if the land gate still
passes", with how to stop it, or asks the owner to merge when `plan` finds that
the land gate holds it for anything but time, the daily limit or a pending
default branch). A review that fails its last round waits on the owner too,
since no review run follows. `fix-pending` → idle: the comment points to the
pull request, where progress continues. `not-actionable` and `done` → clean,
except that a `done` dependency pull request waits on the owner once `plan` has
read the `needs-review` label on it. `blocked` → blocked, with its note as the
owner's move. `failed` that will retry → idle, "retrying next hour".

**Ending.** Once its issue or pull request is closed, the comment says only how
it ended, whatever the last run said: landed, fixed by a pull request, or closed
without one. The report folds away and "Your move" goes. `land` records the
ending of a PR it merges. For every other thread that left the open lists,
`collect` asks GitHub and `plan` records the answer, so a merge by the owner
shows within the hour, and an issue shows its PR's landing. A merged pull
request is final; any other ending is read again for a week, since an issue can
be reopened, and an open thread has none.

The comment changes at `start`, `finish`, `land`, at an ending, and when `plan`
changes a finished task's status, the land gate's reason or whether a dependency
pull request is in the review lane. History keeps the last 50 runs, so the
comment always fits GitHub's limit.

**Badges.** `generate.py` also writes
`docs/readme/badges/<scrubber>-<state>.svg` for Patch, Probe and Rivet, the
scrubbers that own a thread, and `idle`, `work`, `wait`, `happy`, `alarm`.
Comments embed them from
`https://raw.githubusercontent.com/jakob1379/backlog-agent/main/docs/readme/badges/`
(the repo is public and raw serves `image/svg+xml`).

**Report file.** Before its `RESULT` line a child writes markdown to
`work/<slug>.report.md` (`slug` as for the lockfile). `finish` reads it, keeps
it as the thread's latest report and deletes the file. No file keeps the
previous report. A review run's report is the verdict comment it used to post,
`**Feedback read to:**` included.

**Ledger.** `ledger["threads"]["<repo>#<n>"]` holds `comment` (its id), `runs`
(key, kind, started, finished, status, note), `report`, `ended` (how the issue
or pull request was closed), `held` (why the land gate holds its verdict),
`review` (whether a dependency pull request carries `needs-review`) and
`unsent`.

**Writes.** `start`, `finish` and `land` update the thread under the ledger
lock, then release it and upsert the comment: PATCH by id, POST when there is no
id or the PATCH 404s. Upserts take a separate status lock and render from the
ledger's latest state, so overlapping runs on one thread edit one comment in
order. A change sets `unsent` in the same save, and only a successful write of
that same state clears it, so after a failure or a crash the next command that
changes the ledger tries again. A 404 or 410 ends the attempts. With no id, or
an id that 404s, the upsert first looks for the App's status comment among the
thread's last 100 comments, since an earlier run may have posted it and never
learned its id. It posts only when there is none, and tries that once. A failure
prints one line to stderr and moves on. A report that is not a single-link
regular file is skipped.

**Layout.** Badge, a one-line headline, a "Your move" quote when waiting, the
progress line in a code span, the latest report in an open `<details>`, history
in a closed `<details>` with one line per run, and an "Updated" footer. GitHub
strips colour, so state is carried by the badge and the words.

**Tests.** `test_flows.py` runs the real commands against a fake GitHub and
board and tries every order of child results, owner actions, GitHub failures and
actions during a run, up to a depth. A thread must never have more than one
status comment, and after an hourly run in which GitHub answered, the comment
must match what GitHub and the board say. `python3 test_flows.py issue 5 --pr`
explores deeper than the suite does.

## Live

#4 merged on GitHub on 2026-12-03, but the agent runs from its local `main`,
which lacked it until the owner merged `origin/main` there on 2026-12-27. The
11:28 UTC run that day was the first with status comments. bank-focus#24 and
jakob1379.github.io#48 each got one when their build run started, and `finish`
edited it in place with the report. The 13:30 UTC run put the first one on a
pull request, bank-focus#30, when its review run started, and `finish` edited it
with the verdict, a `land`. That comment said "Lands no sooner than 2026-12-28
14:43", though the repo has no land topic, so the gate will not land it:
`finish` does not know what the gate says, and the comment names the gate's
reason only once the next `plan` has recorded it. The next run's `plan`, at
14:29 UTC, did so: the comment now asks the owner to review and merge it, since
"the land gate holds it (shadow)". That run also put a comment on
jakob1379.github.io#55 when its review run started, and `finish` edited it with
the verdict, a `no-land`. The 22:34 UTC run added the fifth thread, on
nix-config#193, for its second review run. Its first verdict, from before status
comments, stays a comment of its own, so the history there says "1 run" beside
"review round 2". The 23:28 UTC run added the sixth, on nix-config#194, in the
same way. On 2026-12-28 the 15:28 UTC run added the seventh and eighth, the
first on dependency pull requests: axon-take-home#2 and #5. The 16:28 UTC run
added the ninth, axon-take-home#6, and the 23:28 UTC run the tenth,
rich-card#77. On 2026-12-30 the 09:28 UTC run added the eleventh,
my-job-search#13. The 13:28 UTC run added the twelfth to the fourteenth,
br18#37, #38 and #39, when their build runs started, and the 14:28 UTC run the
fifteenth to the seventeenth, br18#40, #41 and #42, in the same way. `finish`
edited each of the six to an idle Rivet that points to the pull request.

All five dependency pull requests ended `done` in the review lane, so the owner
has to review and merge them. The first comments on #2 and #5 didn't ask for it:
`done` showed a happy Patch and "Done: …" with no "Your move". Since that run's
fix, the next `plan` makes such a comment ask for the review. The 16:28 UTC
run's `plan` did so on both: they now show a waiting Patch and "Review this pull
request, then merge or close it." For up to an hour after the child ends such a
comment still says "Done": #6's did from 16:33 UTC until the next run's `plan`
edited it at 17:29. The start time in the history is when `plan` claimed the
task, not when its child started: #5's says 16:30 local time, but its child
started at 16:45, after the run's two other children.

The first endings came on 2026-12-27. The owner merged #30 at 14:41 UTC and #55
at 17:47, and the next hourly runs, at 15:29 and 18:29, edited each pull
request's comment and its issue's: the issue's says "Done. Fixed by" the pull
request, and both say "landed as" the merge commit. "Landed" in a comment means
merged, whoever merged it, which is wider than the glossary's Landing. On
2026-12-28 the owner merged nix-config#193 at 12:26 UTC, and the 12:28 run
edited its comment. Its issue, #190, has no status comment, since its only run
was from before them. On 2026-12-30 the 09:28 UTC run edited the comments of
four dependency pull requests. rich-card#77, which the owner had merged, says
"Landed as" the merge commit. axon-take-home#2, #5 and #6 are the first closes
without a merge, and say "Closed without merging." Their bumps are on `main` all
the same, through the owner's merge of axon-take-home#9, which the comments
don't say. The 12:28 UTC run that day edited nix-config#194's to "Landed as" the
merge commit, 25 minutes after the owner merged it. Its latest report still
names the head of its last verdict, not the newer head that was merged. The
13:28 UTC run edited my-job-search#13's to "Landed as" the merge commit, 43
minutes after the owner merged it. Its latest report still advises merging #11
instead, which the owner closed. Not seen live yet: an ending the land gate
made, and a retry after a failed write.

## Left to the builder

Exact wording of headlines, the `failed` idle text, and the history line format.
