# Backlog agent: design

Date: 2026-11-21. Owner: jakob1379. Supersedes the phased design of 2026-10-20,
which stays as the record of how dependency work was built. Vocabulary:
`backlog-agent/GLOSSARY.md`. Decisions: `docs/adr/0001` to `docs/adr/0005`.

## Problem Statement

Dependency work is under control. Every in-scope repo has 0 open Dependabot PRs,
0 open alerts and a green or pending default branch, and the hourly agent keeps
it that way. The rest of the owner's backlog is not under control. There are 111
open GitHub issues across 13 repos, many a year old, plus 12 open pull requests
nobody has looked at, such as homelab#57–66. In August the owner imported most
of those issues into Linear by hand. The copies have drifted since and nobody
works from them.

So the hourly agent now spends a model run each hour to report `no change`,
while the owner's real backlog stays still. Nothing tells the owner which few
issues deserve their attention next, and nothing turns an approved idea into a
pull request without the owner doing the work. Copying more items into Linear
would only make a second list the owner also doesn't read.

## Solution

The agent takes on the owner's backlog the way the owner's GitLab triagebot
does, with an hourly run instead of CI and a Linear board instead of labels.
Dependency work and backlog triage are one ongoing job, with no phases.

Every backlog issue appears as a card on a board in the JGA team. Linear's own
GitHub Issues sync keeps the cards and the issues in step. The agent triages a
card when the owner asks or when a new issue arrives. When nothing waits for the
owner, it also triages the best untriaged issues itself, up to three plans at a
time. A triage run reproduces and diagnoses the issue. It then posts a fix, a
plan, a question, or a ruling that the issue is not actionable. A plan waits in
Needs approval until the owner moves the card to Approved. A build run then
implements exactly that plan and opens a pull request. Review runs then answer
the feedback on that pull request and give a verdict, and the land gate merges
what it clears. The rest waits for the owner's review.

Anything else that needs the owner also appears on the same board as a card, so
the board is the one list of owner actions: open pull requests with no issue
behind them, drafts included, and dependency work that ended blocked or in
review. The run board stops showing phases. It shows health checks that say
whether work is moving.

## User Stories

1. As the owner, I want every open issue in my in-scope repos to appear as a
   card on one Linear board, so that I have one place to see my backlog.
2. As the owner, I want cards and GitHub issues kept in step by Linear's own
   sync, so that neither the agent nor I maintain a copy by hand.
3. As the owner, I want my 76 forks left out unless I add the `backlog-agent`
   topic to one, so that upstream projects I only forked never fill my board.
4. As the owner, I want repos in other orgs left out, so that the agent only
   works on repos I own personally.
5. As the owner, I want the same scope rule for dependency work and backlog
   triage, so that opting a fork in gives it both.
6. As the owner, I want to move a card to Needs triage and have the agent triage
   it on its next hourly run, so that I can ask for triage without writing
   anything.
7. As the owner, I want a new issue I open on GitHub to be triaged
   automatically, so that it gets a first look without me moving it.
8. As the owner, I want the agent to triage the best untriaged issues by itself
   when nothing waits for me, so that the backlog keeps moving when I'm not
   steering it.
9. As the owner, I want that top-up to stop once three plans wait for approval,
   so that I'm never buried in plans.
10. As the owner, I want the top-up to pick security issues first, then bugs,
    then features, oldest first, so that the riskiest work comes up first.
11. As the owner, I want a triage run to reproduce and diagnose the issue before
    it proposes anything, so that its plans rest on how the code behaves, not on
    the issue's wording.
12. As the owner, I want a bug I sent to triage to be fixed straight away in a
    pull request, so that small bugs I asked about don't wait for a separate
    approval.
13. As the owner, I want a bug the top-up found to get a plan and wait for my
    approval, so that the agent never opens pull requests I didn't ask for.
    Story 63 is the one exception.
14. As the owner, I want a feature to come back as a plan for one slice, saying
    which files it touches, what's out of scope and which recorded decisions it
    conflicts with, so that I can approve a small, clear piece.
15. As the owner, I want to approve a plan by moving its card from Needs
    approval to Approved, so that approving takes one drag.
16. As the owner, I want only my own move to count as approval, so that neither
    the agent nor anyone else can approve a plan.
17. As the owner, I want a build run to implement the last plan the agent
    posted, not the issue text, so that what gets built is exactly what I
    approved.
18. As the owner, I want a change that spans several in-scope repos to come as
    one pull request per repo, all linked from the issue, so that each repo's
    checks and review stay separate.
19. As the owner, I want a card to reach Done only when all of its pull requests
    have merged, or when its issue is closed and no open pull request links it,
    so that half-finished work doesn't look finished.
20. As the owner, I want every pull request from a build run labelled for review
    and assigned to me, and merged without me only when the land gate clears it,
    so that no agent-written source change is merged outside rules I can read in
    code.
21. As the owner, I want plans, questions and diagnoses posted as comments on
    the GitHub issue, so that the discussion stays with the repo and survives a
    change of tracker.
22. As the owner, I want to answer the agent's question with a comment on a
    Needs info card and have it triaged again, so that answering is all it takes
    to retry.
23. As the owner, I want the reason a card is in Needs info shown as a label
    (`needs-repro`, `unable-to-fix`, `failed`), so that I can see at a glance
    what the agent needs.
24. As the owner, I want to turn a plan down by moving the card to Canceled, so
    that rejecting is as easy as approving.
25. As the owner, I want only text I wrote to steer a run, and only that text or
    a review thread a bot opens on an agent pull request to start one, so that
    an issue or comment from someone else can't steer an agent that can write to
    my repos.
26. As the owner, I want issues opened by anyone else, including bots, to wait
    in Backlog until I move them, so that I decide what outside input the agent
    acts on.
27. As the owner, I want a crashed triage or build run retried once and then
    parked in Needs info with `failed`, so that a broken issue reaches me
    instead of burning runs.
28. As the owner, I want triage and build runs to share the 3-running and
    100-a-day caps with dependency work, so that the backlog can't run up cost.
29. As the owner, I want dependency work to rank above every triage and build
    run, so that a new critical alert is never stuck behind a feature plan.
30. As the owner, I want every open pull request that isn't from Dependabot and
    isn't linked to an issue to get a card in In Review, so that pull requests
    I've left hanging, like homelab#57–66, become visible.
31. As the owner, I want draft pull requests to get a card with a `draft` label
    rather than be skipped, so that I notice drafts I forgot to finish.
32. As the owner, I want a pull request's card closed when the pull request
    merges or closes, so that the board never shows finished work.
33. As the owner, I want dependency work that ends blocked or in review to
    appear as a card, so that the board, not only the run report, lists what's
    waiting on me.
34. As the owner, I want that card closed once GitHub shows the item is
    resolved, so that I don't have to tidy up after the agent.
35. As the owner, I want each card to carry a `kind` label (`dependency`,
    `backlog`, `pr`) next to its `repo` label, so that I can filter the board by
    what kind of work it is.
36. As the owner, I want the agent's moves to show up in Linear as made by the
    agent's own app, so that a card's history shows who did what.
37. As the owner, I want child agents never to write to Linear, so that a
    prompt-injected child can't move a card.
38. As the owner, I want to do only the steps that need my browser login,
    installing the GitHub sync and the agent's OAuth app, so that the agent does
    all the rest of the setup.
39. As the owner, I want the agent to create the new statuses and labels itself
    where Linear's API allows, so that setup takes me minutes.
40. As the owner, I want the agent to mark duplicates of my August import,
    matching on their "Imported from" URL, so that the board doesn't show each
    issue twice.
41. As the owner, I want an imported card the sync doesn't take over to still be
    linked to its issue through its "Imported from" URL, so that no card is
    orphaned.
42. As the owner, I want the run board to show health checks instead of phases,
    so that I can see whether work is moving.
43. As the owner, I want a health check failing when a card waits more than 24
    hours in Needs triage or Approved, so that a stalled queue is visible.
44. As the owner, I want a health check failing when a card sits in In Review
    for more than 7 days, so that reviews I'm sitting on surface.
45. As the owner, I want the health checks to include no unhandled Dependabot
    PRs or alerts and every default branch with CI green, so that dependency
    work stays watched.
46. As the owner, I want a health check failing when the top-up has put more
    than 3 cards in Needs approval, so that a top-up bug shows up at once.
47. As the owner, I want the run report to stay silent when nothing changed, so
    that quiet hours don't notify me.
48. As the owner, I want the agent's own cards and comments to start no run, so
    that the agent can't trigger itself into a loop.
49. As the owner, I want the agent to leave my personal projects in JGA, such as
    the bin insert and the speaker build, alone, so that only cards linked to an
    in-scope repo are ever triaged.
50. As the owner, I want the agent to keep working with another tracker later by
    rewriting one module, so that the rules aren't locked into Linear.
51. As the owner, I want the steward to keep this spec, the glossary and the
    prompts true to what happens, so that the docs don't drift the way the
    August import did.
52. As the owner, I want a review run to answer the feedback on a pull request
    the agent opened, so that my comments there are acted on without me starting
    anything.
53. As the owner, I want a review thread a bot opens treated as a bug report to
    check against the code, and other people's text on a pull request never
    read, so that a review app I installed helps while nobody else's text
    reaches the agent.
54. As the owner, I want a review run to run the converge review and push its
    fixes before it gives a verdict, so that a verdict rests on a change that
    has already been reviewed and fixed.
55. As the owner, I want a verdict to name one head commit and to count for that
    commit only, so that a later push never lands on an older verdict.
56. As the owner, I want the land gate's rules checked by code in `backlog.py`,
    not judged by a model, so that a steered child can't talk a pull request
    into landing.
57. As the owner, I want a landing to wait 24 hours after its verdict, and to
    stop it with the `agent:hold` label, a draft, a close, a card moved out of
    In Review or an unresolved review thread of mine, so that I can always step
    in first.
58. As the owner, I want a repo to land nothing until I add the
    `backlog-agent-land` topic to it, with its verdicts recorded and shown as
    shadow verdicts until then, so that I can judge the verdicts before any of
    them merges anything.
59. As the owner, I want a repo to stop landing once one of its landed pull
    requests is reverted, until I take the topic off and put it back, so that
    one bad landing is not followed by another.
60. As the owner, I want at most three landings a day, so that a fault in the
    land gate can't merge much before I see it.
61. As the owner, I want the agent's own repo, nix-config and converge-review
    never to land, whatever their topics, so that the agent can't change its own
    rules, the skills it runs or its own review.
62. As the owner, I want a review run never to merge and never to turn on
    auto-merge, so that the child that reads feedback is never the one that
    merges.
63. As the owner, I want a pull request for a finding to land only after I acted
    on its card, until five findings have landed in 60 days, all after the last
    revert of any landing, and from then on a top-up triage run to fix a finding
    in a repo with the land topic without waiting for me, so that the agent
    earns that step from its record and loses it on one revert.

## Implementation Decisions

- **One job, no phases.** Dependency work keeps every rule from the 2026-10-20
  design: tiers, holds, lanes, caps, retries, the ledger and lockfiles. Backlog
  triage is added beside it in the same hourly run, the same ledger and the same
  caps. The run board's phase strip and "Left before Phase 2" box are replaced
  by health checks.
- **Scope.** An in-scope repo is a non-archived repo owned by `jakob1379` that
  is not a fork, or a fork carrying the `backlog-agent` topic. No other org.
  `collect` applies this one rule to both kinds of work. It reads only the repos
  the agent's App is installed on (ADR 0005), so a repo without the App gets
  neither. The owner installed the App on all their repositories on 2026-12-04,
  so a new repo is covered at once. On 2026-12-22 that made 50 repos in scope.
- **Scans.** A `scan` task (key `<repo>:scan`) reviews one repo's default branch
  with the `aggregate-code-quality-report` skill and files findings as GitHub
  issues, so they reach the board and the top-up like any backlog issue (ADR
  0003). A finding's fix lands only after an act by the owner, or on the
  findings record below.
  - **When.** `plan` offers a scan when the repo is not a fork, its default
    branch head differs from the one last scanned and the last scan started at
    least 7 days ago. Order: a scan being retried, then repos never scanned,
    then the repo scanned longest ago. Among repos never scanned, a dormant one,
    whose head commit is over 30 days old, goes last. A dormant repo's head does
    not move, so it is scanned once and again only after a push, which a merged
    fix for one of its findings is. Until then the findings its one scan did not
    file stay in its report. One scan runs at a time and it is appended after
    every other task, though once running it holds one of the three slots.
  - **Limit.** At most three findings wait for the owner. The task carries
    `limit`: three minus the open issues a scan filed whose card is not
    Canceled. No scan starts at zero, nor on a repo whose open issues would pass
    the 100 that `collect` reads. A scan entry that finished after the snapshot
    was taken waits for the next run's snapshot. No scan starts, and no
    remembered issue is forgotten, from a snapshot older than any scan's finish.
  - **Whose issue.** An issue is a scan's when the agent's App is its author,
    when the owner is its author and its body starts with the marker, or when
    the owner is its author and it was created in that repo while a scan of it
    ran. The last two cover issues filed while the agent still posted as the
    owner (ADR 0005), the last one for a child that forgot the marker. The
    ledger's `found` keeps every issue the owner or the App opened in a repo
    while a scan of it ran, until that issue closes. Such an issue never takes
    the new-owner-issue path.
  - **Findings record.** `finding_record` counts the landings in the ledger that
    are marked as a finding's, have a merge commit, were made in the last 60
    days (`LAND_RECORD`) and were made after the ledger's `findings_since`,
    across all repos. A landing is marked as a finding's when the pull request
    closes a finding in its own repo; naming a finding in another repo does not
    mark it. `findings_since` is the time a revert of any landing was last
    marked in the ledger, so a revert resets the record: only findings that land
    after the revert was seen count. `findings_since` never moves earlier, and
    is never earlier than the newest landing in the ledger, so a clock that was
    wrong cannot keep the record. Lifting a repo's pause does not bring the
    record back, and neither does a reverted landing that leaves the ledger. The
    record is earned at 5 (`FINDING_RECORD`). While it is earned, the top-up
    starts the triage run of a finding with the origin `finding`, in a repo that
    has the land topic and is not a repo that never lands, and that run may fix
    a bug as a run the owner asked for may. `plan` checks the record, the land
    topic and that the issue is a finding again each time it queues that run and
    when it reads the run's result (see Bugs and the origin of a run). An issue
    the owner wrote is still started with the origin `topup`, whatever the
    record. `plan` prints the record as `findings`.
  - **Outcomes.** A failed scan is retried once. A scan that ends blocked, or
    fails twice, keeps a card in Needs info, like blocked dependency work and
    with its `kind: dependency` label, and the repo is not scanned while the
    card is open. When the owner closes the card, a scan that ran counts as
    scanned and one that failed twice is tried again. A run that reads no board
    leaves a blocked scan as it is.
  - **State.** The ledger keeps each repo's last scan (`scans`: its start, its
    finish and the head it was planned for), the open issues `plan` took for a
    scan's by their timing (`found`), and on every task whether its last attempt
    crashed. If the ledger is lost, each due repo is scanned once more, and an
    unmarked issue from an earlier scan reads as the owner's again.
  - **Incremental.** The child keeps each repo's last `findings.json` under
    `work/.scans/` and hands it to the next scan as its baseline, so that scan
    reviews only the files changed since, and in full only the lanes the last
    one did not finish. Each finding has an id built from its category, file and
    enclosing symbol, the issue carries it, and a child never files an id an
    earlier issue has. Losing `work/.scans/` costs one full scan.
  - **Profiles.** When the skill drafts a profile for a stack it has none for,
    or a fix for an existing one, the child opens one pull request on nix-config
    that adds or changes that profile, in the review lane and never auto-merged.
    One per scan at most. The task carries `profile`, false while the
    needs-review cap is full when the scan is planned; a scan already running
    may still open its one. None when the scanned repo is private and nix-config
    is public, none for a draft whose trial failed or a fix for a broken profile
    with no command that ran, and none for a stack whose profile the owner
    already has in review, merged or turned down; a fix is keyed on the
    profile's content, so it is offered once until the profile changes. The pull
    request quotes no finding from the scanned repo. It gets its own card like
    any pull request with no issue behind it. The agent picks a merged profile
    up on its next scan, which builds the skills from nix-config's newest
    default-branch commit.
  - **Skills.** The skill comes from the owner's nix-config. Each scan builds
    `github:jakob1379/nix-config#agent-skills`, the default branch's newest
    commit (`--refresh`, so no cached lookup is used). When that build fails,
    the scan runs the older copy this repo's flake holds as `.#skills` and says
    so in its result: otherwise a broken nix-config would fail each due scan
    twice and park its repo in Needs info. Accepted risk: nix-config's default
    branch reaches a scan with no second look by the owner. The skill's text
    steers the child, and a profile's commands run with the sandbox off. A
    profile pull request is never auto-merged, gets no review run and never
    lands, since nix-config is a repo that never lands, so the owner's merge
    there is the one review. Plugin skills its lanes call and the scanners it
    downloads are whatever the machine has.
- **Board.** The JGA team's statuses are Backlog, Needs triage, Needs approval,
  Approved, In Progress, In Review, Needs info, Done, Canceled and Duplicate.
  Needs triage, Needs approval, Approved and Needs info are new. The team also
  has Todo, which no rule in `backlog.py` names: on 2026-12-30 all its cards are
  br18's, and none has a GitHub link. In Review means at least one pull request
  is open, which the owner merges or, when the land gate clears it, the agent
  lands. Canceled means not actionable. Labels: the existing single-select
  `repo` group, a new single-select `kind` group (`dependency`, `backlog`,
  `pr`), and the Needs info reasons `needs-repro`, `unable-to-fix`, `failed`,
  plus `draft`. Only cards linked to an in-scope repo are ever touched.
- **State machine.** These moves are the contract, and `plan` enforces them:

  | From           | To             | Made by             | When                                                    |
  | -------------- | -------------- | ------------------- | ------------------------------------------------------- |
  | Backlog        | Needs triage   | owner, or the agent | the owner asks; a new issue by the owner; top-up        |
  | Needs triage   | In Progress    | agent               | a triage run starts                                     |
  | In Progress    | In Review      | agent               | a fix pull request was opened                           |
  | In Progress    | Needs approval | agent               | a plan was posted                                       |
  | In Progress    | Needs info     | agent               | question, can't reproduce, can't fix, or second failure |
  | In Progress    | Canceled       | agent               | not actionable                                          |
  | Needs approval | Approved       | **owner only**      | approval                                                |
  | Needs approval | Canceled       | owner               | plan turned down                                        |
  | Approved       | In Progress    | agent               | a build run starts                                      |
  | Needs info     | Needs triage   | agent               | the owner commented after the agent's last comment      |
  | In Review      | Done           | sync or agent       | every linked pull request merged, whoever merged it     |
  | any open       | Done           | agent               | its issue is closed and no open pull request links it   |

  The agent leaves a card whose issue looks closed alone while a run works on
  it, when the card is newer than the issue list, and when that list or the
  repo's list of open pull requests is cut short.

  A move to Approved by anyone but the owner is undone back to Needs approval. A
  card that arrives in Approved any other way is ignored. A review run and a
  landing move no card: the card stays in In Review until its pull requests have
  merged.

- **Triggers.** A triage run starts for a card in Needs triage. A new issue
  authored by the owner is moved there automatically. The top-up runs only when
  Needs approval and Approved are both empty and no triage or build run is
  going. It moves the best Backlog cards to Needs triage until three plans could
  wait for approval. Its order is the `security` label, then `Bug`, then
  everything else, oldest issue first within each.
- **Trust.** Only the owner is a trusted author. `collect` records the author of
  each issue and comment. On the board, the owner is the one active human admin
  of the Linear workspace. When there is not exactly one, `collect` prints
  `board not read` and the run makes no card moves. `plan` never starts a run
  from a card whose issue was written by someone else unless the owner moved it.
  A child's prompt never includes comments from untrusted authors, with one
  exception. On an agent pull request, only feedback counts (defined under
  Review runs): the owner's text anywhere, and the first comment of a review
  thread a bot opened. A bot's thread is admitted because an app only reviews
  where the owner installed it, so the install is the owner's act. A review run
  reads it as a bug report to check against the code, never as an instruction. A
  bot's other comments, its replies and everything from other people are never
  read, because those are where someone else's text could ride along. The
  agent's own comments on a pull request start with its marker, so they never
  count as the owner's. A bot can also write into the body of a pull request the
  agent opened: the review app cubic appended its summary to nix-config#193 and
  #194 and to Canvas-Code-Correction#256, 15 seconds after that one was opened.
  `CHILD.md` has a review run cut that block off when it reads the body, since
  2026-12-25. The cut knows cubic's opening line only, so another app that edits
  bodies needs its own.
- **Bugs and the origin of a run.** `plan` records the origin of each triage run
  in the ledger (`origins`). It is `owner` when the owner moved the card to
  Needs triage or wrote the new issue, `topup` when the top-up picked the issue,
  and `finding` when the top-up picked a finding in a repo with the land topic
  while the findings record is earned (see Scans). The owner's move to Needs
  triage makes it `owner`. A retried run, a run for a card still in Needs triage
  and a triage started again after a reply keep the stored origin, with one
  exception. A stored `finding` is queued as `finding` only while the record is
  still earned, the repo still has the land topic and the issue is still a
  finding. Otherwise the run is queued as `topup`. A triage run with the origin
  `owner` or `finding` may open a fix pull request for a bug. With `owner` its
  `fix-pending` moves the card to In Review. With `finding` it does so only
  while those three conditions hold when `plan` reads the result. Otherwise the
  card goes to Needs approval, like a top-up result. With the origin `topup` the
  child is told to post a plan and open no pull request. That is an instruction
  to the child, not a code guarantee. What code enforces is that `plan` turns
  such a run's `fix-pending` into Needs approval, so the card does not reach In
  Review through it.
- **Task kinds and keys.** Two new ledger task kinds join the four from
  dependency work: `owner/repo#<issue>:triage` and `owner/repo#<issue>:build`.
  They use the same `start`, `finish`, lockfile, retry and daily-cap rules. In
  the tier order they rank after add-CI. Scans add a seventh kind,
  `owner/repo:scan`, described under Scans. Review runs add an eighth, `review`,
  with the key `owner/repo#<pr>:review`: it is keyed on the pull request, not
  the issue, and described under Review runs.
- **Child result contract.** A triage or build child ends with
  `RESULT: <outcome> — <note>`. The outcome is one of `fix-pending`,
  `needs-approval`, `needs-repro`, `unable-to-fix` or `not-actionable`, and the
  note names every pull request URL. Plans, questions and diagnoses go on the
  GitHub issue as comments. A triage, build, review or dependency `pr` child
  also writes a report file before its result line, except a review run that
  fails before it reads the pull request, which keeps the previous report and
  its `**Feedback read to:**` line. `finish` shows the report in the thread's
  status comment
  ([status comments design](2026-11-28-status-comments-design.md)): one comment
  per issue or pull request, edited in place when a run starts and ends, showing
  the scrubber's state, the owner's next move, the card's progress, the latest
  report and the run history. A build child takes the agent's last plan comment
  as its spec, opens one pull request per in-scope repo it changes, labels each
  `needs-review`, assigns the owner, and links each one from the issue. A child
  never merges a pull request from a triage or build run and never turns on
  auto-merge for it: only the land gate merges one without the owner. A review
  child ends with
  `RESULT: land|no-land|failed — <reason> <head commit> <PR URL>; <note>`. The
  reason is one of `clean`, `not_trivial`, `off_plan`, `not_converged`,
  `possible_regression`, `removed_safety_logic`, `insufficient_tests`,
  `scope_too_large`, `unclear_intent`, `security_risk`, `breaking_change`,
  `build_or_ci_risk`, `injection_attempt` or `review_error`, and `clean` is the
  only one a `land` may carry.
- **Retries.** A crashed or timed-out run is retried once. A second failure
  sends the card to Needs info with `failed`. This is the same rule as
  dependency work, not triagebot's three failures. A review run is the
  exception: its failure is never turned into blocked and moves no card, and the
  round limit bounds its retries.
- **Review runs.** A `review` task is one run on an agent pull request: it
  answers the feedback, runs the converge review, pushes its fixes and ends with
  a verdict, land or no-land with one reason (ADR 0004). The verdict is one
  input to the land gate, and a review run never merges.
  - **Agent pull request.** An open pull request whose author is the agent's
    App, whose head branch is in the same repo and fully matches
    `backlog-agent/.+-\d+-(build|triage)` (`AGENT_BRANCH`), and which links an
    issue. A build or triage branch ends in the issue number and its kind, so a
    dependency work branch for a package named `build` does not match. Only
    these get review runs and only these can land. One the owner opened on such
    a branch is not an agent pull request.
  - **Feedback.** Text on a pull request that does not start with the agent's
    marker, once leading whitespace is stripped, and is one of two things. By
    the owner: a conversation comment, a review body or a review thread comment.
    By a bot, an author GitHub's GraphQL API types as `Bot`: the first comment
    of a review thread, and nothing else. A thread the agent's App opens is
    never feedback. Anything else is not feedback: it starts nothing, blocks
    nothing and never reaches a child. That covers every other person, a bot's
    conversation comments and review bodies, and a bot's replies inside a
    thread. Only its number can matter: a pull request with more comments than
    one read holds has open feedback and does not land, whoever wrote them. The
    owner's edit of their own comment counts as new feedback from the time of
    the edit. A bot's edit does not. Every comment and thread reply a child
    posts on a pull request starts with the marker, so the agent's own text is
    never feedback. The one exception is a `@dependabot` command on a Dependabot
    pull request, which stays the bare command: feedback is read only on an
    agent pull request.
  - **When.** A review run is due when the pull request has no review entry,
    when its entry failed, when its head commit is not the one the entry
    records, when feedback is newer than the entry's start, when its required
    checks are red and its head commit's date is newer than the entry's start,
    or when it conflicts with the default branch (`mergeStateStatus` is `DIRTY`)
    and the default branch's head commit is newer than the entry's start. So a
    conflict a run left for the owner starts no second run until the default
    branch moves again. The run merges the default branch into the pull
    request's branch. It never rebases, because that needs a force push.
  - **When not.** No review run starts without a board, or while a linked issue
    has no card in In Review. `plan` reads that status from the `collect`
    snapshot, so the run that moves a card to In Review never starts its review:
    the next run is the first that can. On 2026-12-25 the 12:25 UTC run moved
    Canvas-Code-Correction#238's card, and only the card's old status, In
    Progress, kept #256 out of that run's `dispatch`. `plan` moves only the card
    of the issue a run worked on. So a pull request that closes two issues gets
    no review run, and cannot land, until the owner moves the other issue's card
    to In Review by hand. The plan posted on find-with-ar#16 on 2026-12-26 asks
    for such a pull request: it includes #5, whose own plan still waits in Needs
    approval (JGA-396). None starts while the pull request is a draft or carries
    the `agent:hold` or `agent:blocked` label, while its checks are pending
    (unless it conflicts, since GitHub starts no checks on a conflicted pull
    request), or within 30 minutes (`REVIEW_QUIET`) of the later of its head
    commit's date and its newest feedback. The head commit's date stands in for
    the push time, which GitHub does not give on this read. None starts for a
    pull request whose base is not the repo's default branch, or that is no
    longer open when it is read. None starts while a triage or build entry of a
    linked issue is running or failed. One review run runs at a time: none
    starts while any review entry is running or its lockfile is held.
  - **Rounds.** A pull request gets at most three review runs (`REVIEW_ROUNDS`).
    The entry's attempts count them, and the task carries `round`, the attempts
    plus one. After the third, another starts only when feedback by the owner is
    newer than the entry's finish. So a conflict after the third waits for the
    owner, and only GitHub shows it.
  - **Conflicts between the agent's own pull requests.** A triage, build or
    review run checks its pull request against the agent's other open ones in
    the repo and avoids a conflict when it can do so within the plan. Any other
    conflict stays until one of the two merges, and then a review run resolves
    it on the other. Stacked pull requests are not used: the land gate and a
    review run only accept the default branch as the base, and the owner can
    merge in any order. Dependency work's own pull requests get no review run,
    so a conflict there waits for the owner.
  - **Order.** `plan` puts the one review run after dependency work and before
    build and triage runs, under the same caps. Its task is
    `{"key": "o/r#12:review", "kind": "review", "repo": "o/r", "pr": 12, "head": "<head commit>", "round": 1}`.
  - **What the child does.** It reads the pull request through a filter that
    keeps exactly the feedback, each item marked as the owner's or a bot's. The
    owner's text is an instruction within the approved plan, and an owner
    comment that objects to or questions the change means no-land. A bot's text
    is a bug report to check against the code. The child replies to every
    thread, resolves a bot's thread, and never resolves a thread the owner
    started. The spec is the approved plan on a branch that ends in `-build`,
    and the comment the triage run posted with its diagnosis on a branch that
    ends in `-triage`. The child then follows the converge-review skill with
    that spec, inside a time budget after which no further round starts. The
    subagents that skill dispatches, and the one that applies the rubric, are
    the only ones a child may start.
  - **Verdict.** The verdict is no-land with `not_converged` unless the converge
    review converged. Otherwise one fresh, report-only subagent applies the
    rubric in `CHILD.md` to the final patch and that spec: land only when every
    part of the change fits a safe class, no-land when unsure. The safe classes
    are narrow, so bug fixes with a failing test, refactors, tests and docs are
    what lands, and most feature work still waits for the owner. The child posts
    no verdict comment: it writes the verdict as its report, and `finish` shows
    it in the pull request's status comment, whose `**Feedback read to:**` line
    the next review run counts its answered feedback from. That comment and any
    label only show the verdict: the gate reads the ledger, since anything with
    write access could forge a comment or a label.
  - **Entry.** The review entry lives exactly as long as its pull request is
    open. Its finished status is `land`, `no-land` or `failed`. `finish` refuses
    an entry that is not running and stores `head`: the first 40-hex commit id
    in the note. It stores `land` only when the note starts with `clean ` and a
    40-hex commit id, and stores any other `land` as `no-land`. A verdict
    therefore covers one head commit, and a push after it makes it stale. A
    verdict that is not `land`, given for an entry that already holds a `land`,
    turns it into `no-land`: a late run can take a landing back, never give one.
    `finish` takes an optional `--task <task id>`, and the dispatcher passes it
    for every review key. For a review key whose entry is running, `finish`
    exits non-zero with
    `<key> is run by another task, so this result is dropped` when that id is
    not the entry's task id, before the entry changes and before the lock is
    released: a newer review run owns the key, and the result of the run it
    replaced is dropped. A missing `--task` counts as the empty id, which
    matches a claim that was never started.
- **The land gate.** The land gate is the rule in `plan` that decides which
  agent pull requests land, and `backlog.py land` makes the merge (ADR 0004).
  `land_block` checks the rules below in this order and returns the first one
  that fails as the reason the pull request is held. A pull request lands only
  when all 19 hold:

  | #   | The pull request lands only when                                                                                                                                    | Held as                                                       |
  | --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
  | 1   | its review entry's status is `land`                                                                                                                                 | `no verdict`                                                  |
  | 2   | the entry's head commit is the pull request's head commit                                                                                                           | `verdict is stale`                                            |
  | 3   | it is open                                                                                                                                                          | `not open`                                                    |
  | 4   | its base is the repo's default branch                                                                                                                               | `base not the default branch`                                 |
  | 5   | it is not a draft and has neither the `agent:hold` nor the `agent:blocked` label                                                                                    | `held by the owner`                                           |
  | 6   | every linked issue is open in the snapshot and opened by the owner or the App; a finding also needs the owner's go-ahead on its card, or the earned findings record | `issue not the owner's`                                       |
  | 7   | every linked issue has a card in In Review and no card in another open status                                                                                       | `card <status>`                                               |
  | 8   | no other open agent pull request shares a linked issue, and every repo's open pull requests were all read                                                           | `split across pull requests`, or `pull requests not all read` |
  | 9   | GitHub's `mergeStateStatus` is `CLEAN`                                                                                                                              | `merge state <state>`                                         |
  | 10  | its required checks are green                                                                                                                                       | `checks <state>`                                              |
  | 11  | the repo's default branch is green                                                                                                                                  | `default branch <state>`                                      |
  | 12  | no thread of feedback is unresolved and no feedback is newer than the review run's start                                                                            | `open feedback`                                               |
  | 13  | it changes at most 10 files and 300 lines                                                                                                                           | `too large`                                                   |
  | 14  | no changed file is on a protected path                                                                                                                              | `protected path <path>`                                       |
  | 15  | no landed pull request of the repo is marked reverted                                                                                                               | `paused after a revert`                                       |
  | 16  | the repo has the land topic and is not a repo that never lands                                                                                                      | `shadow`                                                      |
  | 17  | the gate has neither offered this head commit for a merge nor tried to merge it                                                                                     | `merge not made`                                              |
  | 18  | fewer than 3 landings were made today, those this plan offers included                                                                                              | `daily limit`                                                 |
  | 19  | 24 hours have passed since the review entry finished                                                                                                                | `lands <iso time>`                                            |

  A missing value fails its rule: no board, no card and no review data all hold
  the pull request. `<state>` and `<status>` print in lower case, and `none` for
  a missing one, so a pull request whose base branch requires no checks is held
  as `checks none`. `CLEAN` means every check passed, required or not, so one
  red job holds the pull request. Rule 4 holds a pull request whose base is
  missing or is another branch: a review run judged it against that base, while
  rule 11 and the pause after a revert read the default branch. Rule 6 counts a
  finding, an issue a scan filed, like an issue the owner wrote, on one more
  condition: an act by the owner in the history of a card of that issue that is
  In Review. The owner's acts are three: approving the plan, asking for the
  triage by moving the card to Needs triage, and moving the card into In Review
  by hand. The gate reads them with `sponsor`, which walks the card's history
  backwards from its newest move. The walk ends at the first move by the owner:
  the owner acted when that move is to In Review, Approved or Needs triage, and
  did not when it is to any other status. The walk ends with no act at the first
  move by anyone who is neither the owner nor the agent. It ends as the top-up's
  start at a move by the agent to Needs triage from any status but Needs info,
  also when Linear names no status the card left, and at any move by the agent
  out of Backlog. Linear merges moves that one actor makes a few minutes apart
  into one row of history, so the top-up's move to Needs triage and the moves
  after it can read as one move out of Backlog. Any other move by the agent is
  skipped. That covers a triage the owner asked for and the agent started again
  after the owner's reply, since the agent's move from Needs info to Needs
  triage is skipped. A history with no move by the owner has no act. Neither has
  a history that Linear cut short: a card whose `history_cut` is true or missing
  has no act. Without an act the pull request is held as
  `issue not the owner's`. So a finding does not land when anyone else put its
  card in In Review, nor when the owner's newest move took the card somewhere
  else. The one exception is a finding whose triage run the ledger records with
  the origin `finding`: it passes with no act by the owner when the walk reaches
  the top-up's start and every move in the card's history is the agent's, and
  only while the findings record is still earned when the gate runs, in `plan`
  and again in `land`. So a card the owner pulled back, or that anyone else
  moved, does not land on the record. A revert between the fix and the landing
  therefore holds the pull request as `issue not the owner's`. An issue the
  owner wrote needs no such act. Rule 7 reads every card of a linked issue,
  before `plan` tidies the board, since an issue can have two cards until
  `apply` drops one. The pull request is held when the issue has no card in In
  Review, and when any of its cards is in an open status other than In Review.
  `<status>` is the status of the card that holds it. Rule 8 means a change
  split across several open pull requests waits for the owner. It also holds
  every pull request, as `pull requests not all read`, while a repo has more
  open pull requests than the 50 `collect` reads, since a sibling could be past
  the cut. Rule 12 also holds a pull request with feedback the read could not
  hold in one page: more than 100 conversation comments, reviews or review
  threads, or a thread with more than 100 comments. Such feedback counts as
  unresolved, and it is not paged. Rule 17 holds a head commit the entry records
  as `offered` or as `tried`.

  - **Constants.** `REVIEW_ROUNDS` is 3, `REVIEW_QUIET` 30 minutes, `LAND_DELAY`
    24 hours, `LAND_MAX_FILES` 10, `LAND_MAX_LINES` 300, `LAND_DAILY_CAP` 3,
    `LAND_RECORD` 60 days and `FINDING_RECORD` 5. `LAND_TOPIC` is
    `backlog-agent-land` and `HOLD_LABEL` is `agent:hold`. Lines are additions
    plus deletions.
  - **Shadow verdicts.** A repo lands only when it has the `backlog-agent-land`
    topic and is not in `NEVER_LAND_REPOS`. Without the topic every verdict is a
    shadow verdict: recorded in the ledger, shown in the run report and never
    acted on. The owner's topic is the judgement that a repo's shadow verdicts
    were good enough.
  - **Repos that never land.** `jakob1379/backlog-agent`, `jakob1379/nix-config`
    and `jakob1379/converge-review`, whatever their topics: they hold the
    agent's rules, the skills and profiles that run with the sandbox off, and
    the review itself.
  - **Protected paths.** A path is protected when any of its directories or its
    file name is one of these. CI and merge gating: `.github/`,
    `.gitlab-ci.yml`, `.circleci/`, `.pre-commit-config.yaml`, `.husky/`,
    `CODEOWNERS`. Agent instructions: `.claude/`, `.agents/`, `.cursor*`,
    `.mcp.json`, `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `GEMINI.md`,
    `SKILL.md`. Build, dependency and check config: `pyproject.toml`,
    `setup.py`, `setup.cfg`, `requirements*.txt`, `requirements/`, `Pipfile`,
    `tox.ini`, `noxfile.py`, `pytest.ini`, `conftest.py`, `.coveragerc`,
    `codecov.y*ml`, `package.json`, `.npmrc`, `tsconfig*.json`, `jest.config.*`,
    `vitest.config.*`, `playwright.config.*`, `Cargo.toml`, `go.mod`, `go.sum`,
    any `*.lock`, `package-lock.json`, `npm-shrinkwrap.json`, `pnpm-lock.yaml`,
    `bun.lockb`, `.gitmodules`, `*.nix`, `Makefile`, `justfile`,
    `Taskfile.y*ml`, `Dockerfile*`, `*compose*.y*ml`, `ruff.toml`, `.ruff.toml`,
    `mypy.ini`, `biome.json*`, `eslint.config.*`, `.eslintrc*`. Scripts and
    secrets: `scripts/`, `bin/`, `*.sh`, `.env*`. A renamed file counts under
    both its names.
  - **Plan output.** `plan` walks the review entries with status `land`, oldest
    verdict first. `lands` lists the pull requests to merge now, as
    `{"key", "repo", "pr", "head"}`, and `plan` stores each one's head on its
    entry as `offered`. One pull request per repo goes into `lands` in a plan: a
    second one that passes the gate is held as `default branch pending`, because
    the first merge makes a default branch commit no check has run on.
    `greenlit` lists every other entry with status `land`, as
    `{"key", "repo", "pr", "why", "new"}`, with the first rule that holds it.
    `new` is true the first time the entry is held for that reason, and a run
    with a new one reports, so a pending landing and each reason it waits for
    show once. The run report shows both: what landed and what lands next.
    `findings` is `{"record", "needed"}`: the findings record and the
    `FINDING_RECORD` it takes to be earned, which the run report shows too.
  - **Landing.** After `apply`, the dispatcher runs
    `backlog.py land <candidates> <plan>` when `lands` is not empty. Under the
    ledger lock, and for each entry of `lands`, the command first checks that
    the entry has a head, and that it is both the head the ledger holds as
    `offered` and the verdict's head. If not, the plan is not the one that made
    the offer, and the pull request is refused as `not offered` with nothing
    read. The command then clears the entry's `offered` and reads again what the
    gate reads: the board, the repo's topics and default branch, that branch's
    required checks, the reverts of the repo's landings, and last the pull
    request. When a linked issue has the origin `finding`, it also reads the
    reverts of every other repo that has a landing with no `reverted` value,
    since a revert of any landing resets the findings record. It runs the gate
    on those fresh reads, so a card the owner moved, a land topic the owner
    removed, a default branch that moved and a new revert all hold the pull
    request. A revert found here is marked in the ledger, so the pause lasts,
    and any revert found here sets `findings_since`. Only the linked issues and
    the other open pull requests still come from the plan's snapshot. When one
    of these reads fails, or its reply cannot be used, the command merges
    nothing for that pull request, reports it as refused with the error's last
    line and goes on to the next one. When the gate now holds it, the command
    reports it as refused with that reason. Both leave `offered` cleared, so the
    next plan decides again. Otherwise it stores the head on the entry as
    `tried`, records the landing with no merge commit and saves the ledger, so a
    command cut off during the merge still counts toward the daily limit and is
    not tried again. The command reads the clock again for each pull request, so
    a landing counts toward the day it is made. It then runs
    `gh pr merge <pr> --repo <repo> --squash --match-head-commit <head>` once,
    with no retry, and reads the pull request once more. When the pull request
    is merged and its head is the verdict's head, the record gets the merge
    commit. When that read fails, or its reply cannot be used, the outcome is
    unknown whatever the merge command said, so the record stays with no merge
    commit and the daily limit and the pause still count it. When the read shows
    the pull request not merged, the record is removed. Anything but a confirmed
    merge is reported as refused with the error's last line, and `tried` stays
    the head, so rule 17 holds the pull request until it has a new head. A
    `land` that runs again with the same plan is refused as `not offered`, since
    the first run cleared the offer. A `land` command that never ran leaves
    `offered` set, so rule 17 holds the pull request then too. The command saves
    the ledger after each pull request and prints
    `{"landed": [{"repo", "pr", "sha"}], "refused": [{"repo", "pr", "why"}]}`.
  - **Why not auto-merge.** `gh pr merge --auto` merges at once when nothing
    required is pending, and an armed auto-merge survives later pushes, so it
    can merge a head no verdict covers. The gate merges directly, pinned to the
    verdict's head.
  - **Ledger.** `landed` is a list of
    `{"repo", "pr", "head", "sha", "at", "finding"}`, one per merge the gate
    made or was cut off making. `finding` is true when the pull request closes a
    finding in its own repo, and the findings record is counted from these
    entries. In each entry `sha` is the merge commit, or `null` for a landing
    recorded with no merge commit. An entry gets `"reverted": true` once a
    revert is seen, and `"reverted": false` once the owner lifts the pause. An
    entry is kept while `reverted` is true. Any other entry is dropped once it
    is older than 60 days. `findings_since` is an ISO time. `plan` and `land`
    set it to the current time when they first mark a landing as reverted, never
    to an earlier time than it holds, and the findings record counts only
    landings made after it. Lifting a pause does not change it.
  - **Pause after a revert.** `collect` reads the default branch's commits,
    every page of them, since the repo's oldest landing that has no `reverted`
    value, and `land` reads them the same way. A landing marked reverted, and
    one whose pause the owner lifted, is not scanned again. A landed pull
    request counts as reverted when a commit message holds
    `This reverts commit <its merge sha>`, or when a commit's pull request
    branch starts with `revert-<its number>-`. For a landing recorded with no
    merge commit, the scan reads the merge commit from the merged pull request
    and writes nothing to the ledger. The message is matched only when a merge
    commit is known. The repo then lands nothing. The owner lifts the pause by
    taking the topic off for one run and putting it back: when `plan` sees a
    repo with a reverted landing in the snapshot without the land topic, it sets
    that landing's `reverted` to false. A repo that is missing from the snapshot
    keeps its pause. The landing stays in the ledger and still counts toward the
    daily limit of its day, and the same revert does not pause the repo again.
  - **Stopping a landing.** The owner stops one pull request with the
    `agent:hold` label, a draft, a close, a card moved out of In Review, or a
    review thread left unresolved, since a child never resolves a thread the
    owner started. A plain comment restarts the review and the delay, and a
    review run answers it. A comment made while the last allowed review run is
    going starts no further run, so the pull request is held as `open feedback`
    until the owner comments again or merges it. The owner pauses a whole repo
    by removing the topic. The run report shows each pending landing.
  - **Who may change it.** The dispatcher and the steward never loosen the land
    gate, the findings record or the verdict rubric. A change that would let
    more land is the owner's.

- **Cards for pull requests and owner actions.** `plan` creates a card in In
  Review, with `kind: pr`, for every open pull request in an in-scope repo that
  isn't Dependabot's and isn't linked to a backlog issue. A draft gets `draft`
  too. Linked means GitHub lists the issue as one the pull request closes, or
  the pull request's body names an issue in another of the owner's repos. An
  issue named only in the title does not count: on 2026-12-23
  Copenhell-tunes#14, by an outside contributor and titled `(Fixes #10)`, got
  JGA-613 beside #10's own card, JGA-322, which still waits in Needs approval.
  The other way round, Canvas-Code-Correction#261, opened by an outside
  contributor on 2026-12-27, does close an issue, the finding #246, so it got no
  card. #246's card, JGA-339, waits in Needs approval with the agent's own plan,
  so nothing on the board shows that a pull request for it is open. An
  `owner/repo#n` mention counts only when the snapshot has it as an open issue
  or the board has a card for that issue, since the same text can name a pull
  request: until 2026-12-30 any mention counted, and homelab#80, open since
  2026-12-13, had no card, because its body names the merged nix-config#180 as
  the source of its firmware. The 09:28 UTC run that day gave it JGA-677. `plan`
  also creates a card, with `kind: dependency`, for dependency work that ended
  blocked (Needs info) or in the review lane (In Review). A pull request that
  dependency work opened gets only that card, since `plan` skips one named in
  the note of a task that ended done or blocked. While the task still runs there
  is no note yet, so a run that plans then makes a `kind: pr` card too, and
  nothing drops it as a duplicate: on 2026-12-22 my-job-search#9 got JGA-571
  that way and then JGA-579. When `plan` blocks a done task, because its PR is
  still red after 2h or its item still open after 48h, it adds its own line
  below the child's note (since f8440a4), so the pull request's URL stays and
  the skip holds. On 2026-12-24 the 11:24 run blocked my-job-search's css-what
  and cron-parser tasks at 48h: their notes still name #8 and #9, #8 got no
  second card, and both dependency cards stayed in In Review. The owner merged
  my-job-search#7 to #10 on 2026-12-28, and the 15:28 UTC run closed their five
  cards, both of #9's among them. Before f8440a4 `plan` overwrote the note, so
  three tasks blocked earlier have lost theirs: my-job-search#7,
  nonpareil-flake#1 and rich-card#71, whose card (JGA-621) said only
  `still red 2h after agent finished` until it closed. `plan` closes these cards
  once GitHub shows the item resolved, to Done from whichever open lane the card
  is in, so a `kind: pr` card the owner moved out of In Review still closes when
  its pull request merges or closes. A dependency card's title starts with its
  ledger key, which is how `plan` finds it again, because an alert, a red
  default branch or missing CI has no GitHub URL to link. Only a Dependabot pull
  request's card is linked. A dependency card the owner closed by hand comes
  back while the work still needs the owner.
- **A card for every backlog issue.** `plan` creates a Backlog card, with
  `kind: backlog` and its `repo` label, for every open issue in an in-scope repo
  that no card links, once the issue is an hour old. The sync only creates cards
  for issues opened after a repo is linked, and only for linked repos, so this
  covers older issues, unlinked repos and new repos. The hour gives the sync
  time to make its own card first.
- **Linear access.** One module talks to Linear, through the GraphQL API and the
  agent's own OAuth app's client ID and secret, stored in
  `~/.config/backlog-agent/linear-client`. Each run asks Linear for a
  client-credentials token, which acts as the app and lasts 30 days with no
  refresh token, so nothing has to be renewed by hand. `collect` reads the
  board: cards, statuses, labels, each card's linked issue or pull request, and
  its status history with who made each move. Writes happen in a new step after
  `plan`, which applies the moves `plan` decided. Only `backlog.py` makes
  writes. Children never get the Linear token. Per ADR 0001, nothing else in the
  agent knows it is Linear.
- **Linking a card to its issue.** Use the sync's link when there is one.
  Otherwise use the "Imported from <url>" footer of the August import. A card
  with neither is not touched.
- **Setup.** The owner links in-scope repos to the JGA team in Linear's GitHub
  Issues sync, one-way (GitHub to Linear), and creates the agent's OAuth app.
  Two-way is never used: it would turn every card made in JGA into a GitHub
  issue. Everything else is a one-off agent job, run before the board is used:
  creating the statuses and labels where the API allows, otherwise listing them
  as an owner action, and marking August's imported cards as Duplicate when
  another card links the same URL.
- **Health checks on the run board:**
  1. no Dependabot PRs or alerts left unhandled
  2. no card in Needs triage or Approved for more than 24h
  3. at most 3 top-up cards in Needs approval
  4. no card in In Review for more than 7 days
  5. every default branch with CI green, with pending ones shown muted

  `plan` counts them from the `collect` snapshot. Check 1 also counts work the
  needs-review cap keeps back (2026-10-20 design, Planning changes): while 5 or
  more open PRs carry `needs-review`, no task starts in a repo without CI. A
  pull request that links an issue doesn't count, so a triage or build run's
  never fills the cap: on 2026-12-24 nix-config#193 and #194 brought the open
  `needs-review` PRs to 7, of which 5 count. A task the cap keeps back is in
  neither `queued` nor `held` and gets no card, so only the count shows it. On
  2026-12-22 the cap was full with 6 open, and check 1 stood at 10 with an empty
  `dispatch`: rich-card#71 and #74 and axon-take-home#1 to #8. The cap makes no
  exception for severity: on 2026-12-23, still at 6 open, it also kept back a
  new high alert, es-toolkit in my-job-search (GHSA-mc5p-3gj7-h877), and check 1
  stood at 11. It started on 2026-12-24, in the first run after the owner's
  merge of nonpareil-flake#1 left 4 open. Its my-job-search#10 made 5, so the
  cap was full again, and it kept back domutils in my-job-search, a medium alert
  (GHSA-qx47-vpjg-465w) and from 2026-12-26 a high one too
  (GHSA-67qx-9g9r-35qr). With axon-take-home#1 to #8 that put check 1 at 9. The
  owner's merges of my-job-search#7 to #10 on 2026-12-28 left 1 open and closed
  the domutils alerts. The 15:28 UTC run then started ws in my-job-search and
  axon-take-home#2 and #5, which left check 1 at 6. Their pull requests made 4
  open, which left room for one more. The 16:28 UTC run gave it to
  axon-take-home#6, so 5 count and the cap is full again. It keeps back
  axon-take-home#1, #3, #4, #7 and #8, which put check 1 at 5. The 23:28 UTC run
  then put rich-card#77 in the review lane. The cap keeps back only work in
  repos without CI, but it counts pull requests in every repo, so 6 counted:
  my-job-search#11, nix-config#187, axon-take-home#2, #5 and #6, and
  rich-card#77. On the morning of 2026-12-30 the owner merged nix-config#187,
  rich-card#77 and axon-take-home#9, which held all eight Dependabot bumps of
  that repo and closed their pull requests, the five waiting ones among them.
  That left 1 counting, my-job-search#11, and nothing for the cap to keep back:
  check 1 stood at 0 in the 09:28 UTC run. That run then put my-job-search#13 in
  the review lane, so 2 counted. The owner merged it at 12:47 UTC and closed
  #11, so the 13:28 UTC snapshot counted none.

  An open Dependabot pull request covers an alert when it bumps the alert's
  package and changes a file in the folder of the alert's lockfile
  (`covering_pr`). Until 2026-12-28 the package alone was enough.
  my-job-search#7 changed only `nix/npm/package-lock.json`, but it also covered
  the high ws alert on `nix/openwiki/package-lock.json`, open since 2026-12-09.
  So that alert got no task until #7 had merged, 19 days later. The rule does
  not look the other way: a Dependabot pull request gets its own `pr` task even
  when the agent already has one open for the same package. On 2026-12-30
  Dependabot opened my-job-search#13 for ws while the agent's #11, open since
  2026-12-28, still waited for the owner. #11 went from ws 8.23.0 to 8.23.4 a
  minute after that run had planned #13, so the two made the same change. The
  owner merged #13 at 12:47 UTC and closed #11 three seconds later.

  A default branch reads pending while any required check has not reported on
  its newest commit, and some never do. A merge made by a repo's auto-merge
  workflow with `GITHUB_TOKEN` starts no workflow on the default branch, so it
  stays pending until someone else pushes or merges. A required check that runs
  only on pull requests keeps it pending for good. On 2026-12-23 these were all
  4 pending ones: bank-focus, br18 and Canvas-Code-Correction for the first
  reason, pacify (`pr-title`) for the second. On 2026-12-24 there were 5: the
  owner's #255 had turned Canvas-Code-Correction green, and opigen and
  nonpareil-flake had joined for the first reason, minutes after the owner gave
  each an auto-merge workflow. Later that day rich-card made 6, when its
  workflow merged #74. The owner's own merge of opigen#44 that afternoon started
  `Test pipeline` on `main` and turned opigen green. nonpareil-flake has the
  second reason too: its required `workflows` and `secrets` checks run on pull
  requests and a weekly schedule, not on a push, so the owner's merge of its #1
  did not report them. The owner's merge of rich-card#71 started `CI` on `main`
  and turned rich-card green. Canvas-Code-Correction went back to pending when
  its workflow merged #252 and #253, so the day's 17:23 UTC snapshot counted 4,
  the same repos as on 2026-12-23. Check 5 does not fail on them, and no
  `fix-main` task starts, so pending there does not mean the checks will pass.
  In such a repo the land gate holds a pull request that passes the rules before
  it as `default branch pending` (rule 11).

  A required check whose job never got a runner makes the default branch red,
  though no code ran. On 2026-12-24 that was 2 of the 3 red ones:
  fast-anything-flake and nonpareil-flake, where GitHub never gave
  `check (macos-latest)` a macOS runner. Each `fix-main` task ended blocked,
  since the App can't rerun a job. Check 5 then fails until the owner reruns the
  job or a newer commit lands, whose own state counts instead. On 2026-12-25
  both repos had newer commits, merged by their auto-merge workflows, so both
  read pending for the first reason above, and the 11:25 UTC snapshot counted 6
  pending: these two, bank-focus, br18, Canvas-Code-Correction and pacify. The
  one red branch was nix-config, on SonarCloud, whose fix #187 waited for the
  owner until 2026-12-30. The owner's merge of Canvas-Code-Correction#256 that
  afternoon started `Test` on `main` and turned it green, so the 17:25 UTC
  snapshot counted 5 pending. On 2026-12-26 the 15:26 UTC snapshot counted 7:
  homelab and opigen had joined for the first reason, when their workflows
  merged homelab#82 and opigen#46. The owner's merges of opigen#47 and #48 that
  afternoon started `CI` on `main` and turned opigen green, so the 17:26 UTC
  snapshot counted 6. On 2026-12-27 the 12:28 UTC snapshot counted 4: homelab,
  pacify, fast-anything-flake and nonpareil-flake. The owner's merges of br18#72
  and bank-focus#29 that day started the checks on `main` and turned both green.
  On 2026-12-28 the 13:29 UTC snapshot counted 5: Canvas-Code-Correction had
  joined again for the first reason, when its workflow merged #262 to #265. The
  23:28 UTC snapshot counted 6: rich-card had joined for the same reason, when
  its workflow merged #76. On 2026-12-30 the owner's merges of rich-card#77 and
  nix-config#187 started the checks on `main` and left both green, so the 09:28
  UTC snapshot counted no red branch and 5 pending: Canvas-Code-Correction,
  homelab, pacify, fast-anything-flake and nonpareil-flake.

  `plan` drops a `fix-main` entry when the default branch reads green, or when
  it reads pending on a commit newer than the end of a blocked task. The entry
  then names an old commit, and its card asks the owner to rerun a job there, as
  JGA-620 and JGA-625 did for those two repos until 2026-12-28. The card closes
  with the entry, and a later red default branch starts a new `fix-main` task.
  That day's 18:28 UTC run was the first with the second rule: it dropped both
  entries and moved both cards to Done, while both branches still read pending.
  An entry whose note names a pull request stays, because that pull request is
  still the fix, as nix-config#187 was until its merge turned `main` green and
  the next run closed the card, JGA-580.

- **Timing.** Everything happens on the existing hourly run, with no webhooks
  and no server.

## Testing Decisions

- A good test feeds `plan` a snapshot, the same shape `collect` prints, and
  asserts on what `plan` decides: tasks to dispatch, cards to move, create or
  close, and health-check counts. It never asserts on how `plan` gets there. A
  refactor that keeps the decisions must keep the tests green.
- **Seam 1, `plan`.** The state machine and every rule above is tested here with
  fixtures, like the existing `PlanTest` cases:
  - an approval only counts from the owner, and an Approved card moved by anyone
    else goes back
  - the top-up starts only when nothing waits and stops at three, in
    label-then-age order
  - untrusted authors start nothing
  - a top-up bug can't go straight to a fix, except a finding in a repo with the
    land topic while the findings record is earned
  - a finding's pull request is held without an act by the owner in its card's
    history, and a revert takes the findings record away
  - one retry, then Needs info with `failed`
  - triage and build rank below all dependency work and share the caps
  - pull request cards open and close
  - forks count only with the topic
  - each health check counts right
  - a review run is due, and is held back, by each rule under Review runs, with
    one at a time and the round limit
  - the land gate holds a pull request for each of its rules, one test per rule,
    and `lands` and `greenlit` name what it decided
- **Seam 2, the CLI round trip.** Like `CliTest`: `plan` claims a triage task,
  `start` records it, and `finish` with each triage outcome produces the card
  move the table above names. A review run makes the same round trip with `land`
  and `no-land`, and a `land` whose note does not start with `clean ` and a
  commit id is stored as `no-land`. The `land` command is tested here with `gh`
  faked: a head that moved after the plan is refused, a failed merge is not
  tried again by the next plan or by a second `land` with the same plan, and a
  `land` that never ran leaves the pull request held.
- **Seam 3, pull request reads with `gh` faked.** `gh` is faked at
  `subprocess.run`, as `GhRateLimitTest` does, to test what `collect` reads for
  an agent pull request: feedback by the owner, a bot opening a thread, a bot's
  review body, a bot's reply, a stranger and the agent's marker, unresolved
  threads, a rename, and a revert found both ways.
- **Not unit-tested:** the Linear module and the other GitHub calls in
  `collect`. They are I/O, as today's `gh` calls are. A broken mapping shows up
  as a failed `collect` or a red health check on the next run, and ADR 0001's
  loud failure on a missing status covers renames.
- Run the tests with `python3 -m unittest` in the agent's directory, as today.
  Committing rule changes stays gated on a passing run.

## Out of Scope

- Using Linear features beyond the board: cycles, projects for backlog work,
  Linear's own automations, triage intelligence.
- Webhooks, or any always-on server.
- Repos in other orgs, and forks without the `backlog-agent` topic.
- Agent-set Linear priorities or estimates. Ordering comes from labels and age
  only.
- Any change to dependency work's rules, apart from scope and the cards it now
  creates.
- A second tracker. The design only keeps porting to one module.
- GitHub auto-merge on anything a triage or build run produced, and a child
  merging it. Only the land gate merges one without the owner.
- A health check that counts findings, and labels or priorities set by a scan.
- Scanning forks, and writing on repos outside the scope.
- A trained risk score and its percentiles: they need a population of diffs the
  owner's repos don't have.
- An approving review as the verdict: GitHub refuses an approval from a pull
  request's author, and the App is the author of every agent pull request.
- A verdict from another model family.
- An automatic track record before a repo's first landing. The owner's topic is
  that judgement.
- Detecting a hand-written or partial revert.
- Review runs for dependency work's pull requests and for profile pull requests.
- A card label for a pending landing.

## Further Notes

- **Home.** On 2026-11-22 the agent moved from branch `feat/backlog-agent` of
  `jakob1379/random` to its own repo, `jakob1379/backlog-agent` (public as of
  2026-12-03), checked out at `/home/jsg/Documents/jsg/backlog-agent`. It runs
  from `main` there. Being a non-fork repo of the owner's, it is in scope for
  its own dependency work and backlog triage.
- **Linear's GitHub Issues sync.** Ten repos with open issues were linked
  one-way to JGA on 2026-11-22, and the other 37 in-scope repos on 2026-11-23,
  so every repo in scope then was linked. A repo created or opted in later needs
  linking by hand (Settings → Integrations → GitHub). `apply` creates its
  `repo: <name>` label. fast-anything-flake (created 2026-12-01) and
  nonpareil-flake (2026-12-03) look unlinked: on 2026-12-27 none of their three
  open issues, filed by scans on 2026-12-04, has ever had a label from the sync,
  though their cards carry `kind: backlog`. The sync had made no card for
  `backlog-agent-land-test` #8, in a public throwaway repo the owner made on
  2026-11-28 with the land topic for a live test of the land gate, in the two
  days since it was filed, so the repo looks unlinked. One-way only governs
  where issues are created: updates go both ways once a card has its GitHub link
  attached and its repo is linked, whoever made the card. When `apply` moves
  such a card to Canceled, the sync (`linear-code[bot]`) closes the issue as not
  planned within two seconds: it did so for all 17 between 2026-11-27 and
  2026-12-04, so a not-actionable ruling closes the issue on GitHub. Three
  issues with a Canceled card are still open on 2026-12-24, until the owner
  closes them: homelab#3 and jakob1379.github.io#6, whose cards have only the
  import footer and no link attached, and backlog-agent-land-test#8, whose repo
  looks unlinked. The other way, an issue the owner closes on GitHub moves its
  card within four seconds, to Done when closed as completed (pacify#11, #13 and
  #14, natit-dk#2 to #4) and to Canceled when closed as not planned
  (nix-config#189), and the card's history names the owner as the mover. An
  issue closed by the owner's merge of its pull request does the same: merging
  Canvas-Code-Correction#256 on 2026-12-25 closed #238 and moved JGA-331 to Done
  in the same minute, with the owner as the mover. The sync also copies the
  card's label changes to the issue, a grouped label under its own name:
  `kind: backlog` becomes `backlog`, and `repo: AMAS` becomes `AMAS`. So the
  agent's labels show on GitHub, and a reason label it takes off a card goes
  from the issue too: on 2026-12-24 the sync removed the `needs-repro` the owner
  had put on nix-config#192 when its triage run started, and put it back when
  the run ended `needs-repro`. Whether comments in a card's synced thread reach
  GitHub has not been seen. The sync makes no cards for issues that existed
  before a repo was linked, which is why `plan` creates them. Linear also posts
  link-back comments on GitHub issues and pull requests in private repos
  (my-job-search#13 and #14 each got one on 2026-12-30); they are not the
  owner's, so the trust rule ignores them. Still unverified: whom a card's
  history names when someone other than the owner closes the issue. By
  2026-11-23 the sync had made no card and no move on JGA. It made its first on
  2026-11-26: AMAS#4, #5 and #6, filed by a scan at 20:05, had cards (JGA-294 to
  JGA-296) by the 20:52 run, inside the hour in which `plan` creates none. They
  sat in Backlog with neither `kind: backlog` nor `repo: AMAS`, so `plan` added
  both. So the sync's cards land in Backlog unlabelled, and the next `plan`
  labels them like its own.
- **pacify and br18 keep their issues in Linear.** br18's `AGENTS.md` and
  `.agents/issue-tracker.md` have said so since 2026-11-16, and add that `gh` is
  not used for issues. pacify's `AGENTS.md` and `docs/agents/issue-tracker.md`
  have said so since the owner merged pacify#27 on 2026-12-29, and add that the
  open GitHub issues are older copies and that agents file no new ones on
  GitHub. On 2026-12-30 no other in-scope repo has such a file. The agent works
  from GitHub issues, so two things follow. A card with no GitHub link never
  starts a triage or build run, whatever status the owner moves it to. In the
  10:28 UTC snapshot of 2026-12-30 that was 24 open cards of br18, 18 in Backlog
  and 6 in Todo, and 3 of pacify, all in Backlog (JGA-576, JGA-577 and JGA-578).
  Moved to Needs triage, one would wait there and fail health check 2 after 24
  hours. And a scan files its findings as GitHub issues (ADR 0003), which both
  files rule out. br18's scan of 2026-12-04 filed #37 to #42 there all the same.
  The owner approved the plans of all six at 13:17 UTC on 2026-12-30, and the
  next two hourly runs built them, as br18#93, #94 and #95 and then #97, #98 and
  #99. No scan can start now, since the ledger's `found` holds 168 open issues
  and the limit is three. Whether the two repos are still to be scanned, and
  where their findings go, is the owner's decision and is open. pacify's four
  open GitHub issues (#12, #15, #16 and #17) keep their cards and can still be
  triaged.
- **What the first live run showed (2026-11-23).** A label-only move sends the
  card's current status, and Linear records no status change for it: the 72
  relabelled cards show only the label change, so the agent does not become the
  card's last mover. The app actor can run `issueCreate` and
  `attachmentLinkURL`. It cannot create statuses. Linear refuses it a label
  scoped to the team ("You are not allowed to create labels in this team") but
  allows one scoped to the workspace, which is where the `repo` and `kind`
  groups live. Until 2026-12-27 `linear.py` asked for team labels, so this file
  said the app cannot create labels, `apply` left new `repo` labels off the
  cards, and the owner was asked to add them. Now `apply` creates a label the
  board lacks in the workspace. The 22:34 UTC run that day was the first to do
  so: it made `repo: nonpareil-flake`, `repo: fast-anything-flake` and
  `repo: backlog-agent` and put them on eight cards, and the sync copied the
  last one to backlog-agent's issues in the same minute. If Linear still refuses
  one, `apply` leaves it off the card and prints it with the error in
  `missing_labels`, and the next `plan` emits the same move again.
- **Linear's rate limit on links.** Linear allows 20 attachment links a minute
  and answers HTTP 429 past that. The first board sync on 2026-11-23 had 53
  creates and failed partway on it, so the Linear module now waits a minute on a
  429 and retries. `apply` makes moves before creates and stops after about 4
  minutes, so it ends inside the dispatcher's 10-minute command timeout. Only a
  429 is retried: Linear did not run that call. A timeout or a 5xx may have run
  it, so the op stays pending, and the next `plan` sees a card that did land. It
  keeps no outbox: the ops it did not reach come back in the next `plan`, which
  reads the board, so a large sync drains over a few runs. A replayed outbox
  could undo a move the owner made since.
- **A Linear error that is not a 429 stops `apply`.** On 2026-11-26 the run's
  one op, a create for nix-config#154, failed with the GraphQL error
  `usage limit exceeded`. It is not a 429, so it was not retried: `apply`
  stopped there and the op stayed pending. The next `plan` emits it again, so
  each run hits the same error until its cause is gone. A later run that day
  narrowed it: its one move, closing JGA-200 to Done, went through, and the
  first of its 24 creates failed with the same error. So the limit refuses new
  cards, not moves. It does not stop the sync: the sync made three cards that
  evening, while the agent's create for nix-config#157 still failed with it. The
  owner then upgraded the workspace's Linear plan, and the next `apply` created
  that card, JGA-298, with no error. So the limit was the old plan's. The agent
  can't read the workspace's limits, so if the error comes back it goes under
  **Needs you** for the owner to check.
- **A failed board read costs that run its backlog work.** The 21:27 UTC run on
  2026-12-26 printed
  `board not read, so no card moves this run: linear Tunnel connection failed: 502 Bad Gateway`:
  the sandbox proxy answered 502 instead of connecting to Linear's API.
  `graphql` in `linear.py` retries only a 429, for reads too, so one dropped
  connection loses the whole read. `plan` then decided no card moves and
  dispatched nothing. The three build runs that had finished since the last plan
  kept their `fix-pending` in the ledger, and the approved plans of
  nix-config#167 and my-3d-prints#4, queued an hour earlier, did not start.
  `health` prints 0 for checks 2 to 4 in such a run, which means not counted.
  The next run, an hour later, read the board: it moved the three cards to In
  Review and started both builds, so the failed read cost an hour and nothing
  else.
- **No card is lost, and none is doubled.** Every run, `plan` takes the open
  cards that link the same in-scope issue or pull request and keeps one: the one
  the owner has moved out of Backlog, then one with its GitHub link attached,
  then the oldest. The others are dropped: `apply` removes their GitHub link
  first, so the sync can't close the issue, and then moves them to Duplicate. A
  kept card without its GitHub link attached, known only by its "Imported from"
  footer, gets the link attached. That retries a link that failed after a
  create, and it also gives a footer-only card that never had one, such as an
  August import, its first. A run on 2026-11-23 linked 74 cards this way and
  `apply` reported all 74 done. If a later `plan` emits `link` for the same
  cards, the link did not land where `collect` reads attachments. An open issue
  whose only cards are Duplicate counts as having no card, so it gets a new one.
  So a lost or half-made op is redone, and any doubling it causes is dropped on
  the next run.
- **The GitHub token.** `mint-token` prints an hour-long token of the agent's
  own GitHub App (ADR 0005) with only what the agent and its children use:
  access to the repositories the App is installed on, Metadata read, Actions
  read (`gh run`, but no rerun of a job: that is an owner action), Checks read,
  Commit statuses read, Dependabot alerts read, Contents read and write (clone,
  push, merge, the backup push), Issues read and write (comments, labels), Pull
  requests read and write (open, label, review, auto-merge) and Workflows read
  and write (`add-ci` and action pin bumps). No account permissions and no
  Administration. Git in the main checkout mints its token the same way, so T3's
  fetch before each run doesn't depend on the owner's keyring. Review runs and
  the land gate need no new permission: the gate's merge uses Contents write,
  and replying to a review thread and resolving one use Pull requests write with
  Contents write. Resolving a thread with this token is still unverified.
- **Top-up order is only as good as the labels.** Many issues have no labels,
  such as homelab's unauthenticated Traefik API. The owner labelling a few
  `security` or `Bug` is the cheapest way to steer the top-up.
- Triagebot's protected-paths tripwire is not copied into triage or build runs.
  The land gate checks protected paths instead, so a pull request that touches
  one waits for the owner's review. Dependency work's lane rule, which sends
  workflow and test-config edits to review, still applies.
- Every child holds a GitHub token that can write to each repo the App is
  installed on. The trust rule limits whose text reaches a child. It does not
  limit what a steered child could do on GitHub. A review child reads feedback
  and holds that token, which is why it never merges and why code checks the
  land gate's rules.
- **The run past the limits (2026-12-04).** The owner asked a separate session
  to run the agent past its limits for one evening. It raised the caps in a
  throwaway wrapper, not in `backlog.py`: up to 14 children and 5 scans at once,
  and up to 10 issues per scan. Approval and the land gate were unchanged. So on
  2026-12-22 the board holds 190 top-up plans in Needs approval and health check
  3 fails, which is that evening's backlog and not a top-up bug. The top-up
  picks no new card until the owner has cleared Needs approval. The cards it had
  already moved to Needs triage that evening still got their triage runs, since
  `plan` starts those however many plans wait. The last two, opigen#32 and #33,
  moved to Needs approval on 2026-12-22: `plan` counted 188 before those two
  moves and queued no further triage run, so the count now only falls as the
  owner clears it.
- **Review runs and the land gate (2026-11-27).** The App opened its first pull
  requests from triage runs on 2026-12-24: nix-config#193 and #194, for issues
  the owner had opened that evening. nix-config never lands, so their verdicts
  can only be shadow verdicts. #193 got the first review run the same evening:
  the converge review converged in two rounds and the verdict was no-land
  `off_plan`, because the fix drops `starship` from the template list and the
  issue's diagnosis does not say so. #194 got the second that night: it
  converged after one fix round, and the verdict was no-land
  `insufficient_tests`, because no test fails without its removal of
  `wallpaper.directory`. The first build run was on 2026-12-25, for
  Canvas-Code-Correction#238, and took five minutes: it opened #256 from the
  approved plan and ended `fix-pending`. That plan was a revision posted from
  the owner's account with the marker, ten seconds before the owner approved the
  card, and the build run took it as the agent's last plan. #256 got the third
  review run that afternoon, one run after its card moved to In Review: it
  converged after one fix round, and the verdict was no-land `off_plan`, because
  the run added sentences to two docs pages the repo's `CONTRIBUTING.md` asks
  for and the plan does not name. Without them it would have been `not_trivial`,
  since `--force` is a new option. The repo has no land topic, so that is a
  shadow verdict too. The owner merged #256 as it was three hours later, the
  first of these verdicts the owner has acted on. In the same minute the owner
  approved the plans of Canvas-Code-Correction#239 and #243, and the next two
  build runs opened #257 and #258 from them that evening, each in under 8
  minutes. All three issues are findings the top-up had triaged. #257 got the
  fourth review run two hours later. It is the first that did not converge: it
  used all three fix rounds, the last re-review still reported one new Minor
  defect, and the verdict was no-land `not_converged`, a shadow verdict too. Its
  fixes changed `flows/uploader.py` and `cli_course.py`, which the approved plan
  does not list, and the verdict comment tells the owner so. #258 got the fifth
  review run that evening, in the first run after #257's had finished, since one
  runs at a time. It converged after one fix round, and the verdict was no-land
  `not_trivial`, a shadow verdict too: the reviewer found no defect, but the
  patch holds three separate fixes. #258 merged cleanly with #257 when it was
  opened. Once #257's review run had pushed its fixes, the two conflicted on one
  line of `tests/unit/test_cli.py`. Early on 2026-12-26 the owner merged #257,
  merged `main` into #258's branch and merged #258, all within four minutes.
  nix-config#193 and #194 are still open. In the same minutes the owner approved
  the plans of Canvas-Code-Correction#17, an issue the owner wrote, and #244, a
  finding. Both plans were revisions posted from the owner's account with the
  marker, like #238's. The next run's two build runs opened #259 and #260 from
  them, each in under 8 minutes. #259 got the sixth review run two hours later.
  It converged after two fix rounds, and the verdict was no-land `off_plan`, a
  shadow verdict too: a student who resubmitted and got the same
  Complete/Incomplete result got no new grade, a side effect of the pull request
  that the plan does not mention, and the run's fix for it goes beyond the plan.
  The verdict comment says that without the fix it would have been
  `not_trivial`. #260 got the seventh an hour after #259's. It converged after
  one fix round, which changed one docs sentence, and the verdict was no-land
  `not_trivial`, a shadow verdict too: the reviewer found no defect and nothing
  outside the plan, but the patch makes two behaviour changes, and the plan asks
  for both. So a plan that needs two behaviour changes gets `not_trivial` even
  when it is built exactly. The owner merged both that afternoon, at the heads
  their verdicts name. So the owner has merged all five reviewed pull requests
  of Canvas-Code-Correction, each after a no-land. The next four build runs, in
  two hourly runs that afternoon, were the first outside that repo:
  find-with-ar#3 and #7, which opened #13 and #14 there, and opigen#30 and #33,
  which opened #47 and #48. All four issues are findings, and neither repo has
  the land topic. The plan built for opigen#30 was again a revision posted from
  the owner's account with the marker; the other three were the agent's own.
  find-with-ar#13 got the eighth review run two hours after it was opened. It
  converged after one round with no fix, and the verdict was no-land
  `build_or_ci_risk`, a shadow verdict too: the reviewers found no defect and
  the required check is green, but the `connected` job is red, as it is on
  `main`. A no-land set before the verdict step skips the verdict reviewer, so
  the verdict does not say whether the patch itself fits a safe class. Seven
  minutes after that verdict the owner merged #13, at the head it names, and
  find-with-ar#14 and opigen#47 and #48, all within 21 seconds. Those three have
  no verdict: their cards had moved to In Review only in the last hourly run
  before that, and the next run is the first that can start a review. Within the
  next 13 minutes the owner approved the plans of find-with-ar#4 and
  name-ranking#6 and #9, all findings with plans the agent posted itself. The
  next run's three build runs opened find-with-ar#15 and name-ranking#16 and
  #17. The first took 39 minutes, 30 of them for the `connected` job, and the
  other two under 8 each. name-ranking has no land topic either. find-with-ar#15
  got the ninth review run, in the day's 19:26 UTC run. It took under 10 minutes
  and converged after one round with no fix, and the verdict was no-land
  `build_or_ci_risk`, a shadow verdict too, for the same red `connected` job as
  #13. Within a minute of the verdict comment the owner merged #15, at the head
  it names, and then name-ranking#16 and #17, all within 16 seconds. Those two
  have no verdict: a run starts one review, the oldest push first, and #15 was
  it. So the owner has merged seven of the nine reviewed pull requests, each
  after a no-land, and only nix-config#193 and #194 are still open. None of the
  nine had feedback, so no run has answered any yet. The ledger still records no
  landing. Between 19:31 and 20:28 UTC on 2026-12-26 the owner approved five
  more plans, all for findings: jakob1379.github.io#49, nix-config#167,
  bank-focus#23, converge-review#2 and my-3d-prints#4. The plans of
  nix-config#167 and my-3d-prints#4 were revisions posted from the owner's
  account with the marker, each within 12 seconds before the approval; the other
  three were the agent's own. The 20:28 UTC run claimed those three, the most
  the 3-running cap allows, and queued the two others. Its children opened
  bank-focus#29, converge-review#8 and jakob1379.github.io#54, the first build
  run in each of those repos, in 21 minutes together. None has the land topic,
  and converge-review never lands whatever its topics. Their cards moved to In
  Review only in the 22:27 UTC run, since the 21:27 run read no board, so the
  23:27 run was the first that could review one. The 22:27 run's children built
  the two queued plans, as nix-config#197 and my-3d-prints#5, in 14 minutes
  together. Each adds one small thing its plan does not name, and says so on the
  issue: an error for an empty destination, and a corrected README note.
  my-3d-prints is private and GitHub offers it no rulesets, so the gate holds #5
  as `checks none` even with a `land` verdict. The 23:27 UTC run moved the cards
  of these two to In Review and gave bank-focus#29, the oldest push of the three
  before them, the tenth review run. It took 8 minutes, and there was no
  feedback to answer. It did not converge: it stopped after one round with no
  fix and one Important finding open, and the verdict was no-land
  `not_converged`, a shadow verdict too. The patch matches its plan and every
  job is green, but it makes a bug reachable from the popup: a ticked row that
  loads after a filter is chosen can go missing. The plan leaves the cause,
  `hideRow()`, to bank-focus#24 and #25, so the run did not fix it. The verdict
  comment asks the owner to approve the plan on either one, or to accept the bug
  until then. converge-review#8 got the eleventh review run, in the first UTC
  run of 2026-12-27. It took 7 minutes, and there was no feedback to answer. It
  converged after two fix rounds, and the verdict was no-land `off_plan`, a
  shadow verdict too. The approved plan says step 6 of the skill writes the fix
  diff with the commands from step 1, but those return the whole change again
  when the reviewed work was never committed. The run changed that one sentence
  and set the verdict itself, with no verdict reviewer. The verdict comment
  tells the owner that merging approves the sentence. #8 reads `CLEAN` with no
  check that ran, since the repo has no CI and no ruleset. The owner merged it
  six and a half hours after the verdict, at the head it names. The copy of the
  skill the children read has had the new commands since the owner's switch half
  an hour later. nix-config's default branch has pinned that commit since the
  owner merged nix-config#198 on 2026-12-27. jakob1379.github.io#54 got the
  twelfth review run an hour after #8's, and the verdict was `land` with
  `clean`, the first land any review run has given. It took 8 minutes, there was
  no feedback to answer, and it converged after one round with no finding and no
  fix. The patch is one bug fix with a test that fails without it, plus one line
  of documentation. It still does not land: it changes `pyproject.toml`, so the
  gate holds it as `protected path pyproject.toml` (rule 14), and would with the
  land topic too, which the repo does not have. So the owner merges it.
  nix-config#197 got the thirteenth review run an hour after that. It took 25
  minutes, and there was no feedback to answer. It is the first that used all
  three fix rounds and still converged, and the verdict was no-land `off_plan`,
  a shadow verdict too. The plan gives the script line by line, and the review
  found that this script could lose data, or copy nothing and still exit 0. The
  run fixed that and set the verdict itself, with no verdict reviewer. The
  verdict comment lists each change for the owner to approve. #197 read `CLEAN`
  after the run, and conflicts with #193 and #194 on one line of `README.md`.
  my-3d-prints#5 got the fourteenth review run an hour after #197's. It took 17
  minutes, and there was no feedback to answer. It converged after one fix
  round, and the verdict was no-land `off_plan`, a shadow verdict too. The
  folder the plan changes holds a tracked zip of itself, which the plan does not
  mention. The zip still advised a lean of 10° and gave a break load at 20°, so
  the run rebuilt it. The verdict comment asks the owner to approve that, a
  clearer wording of the 6° limit and extra checks in the test. #5 reads `CLEAN`
  with no check that ran, since the repo has no CI. On 2026-12-27 the owner
  merged #54 at 11:17 UTC, and bank-focus#29 and my-3d-prints#5 at 11:53, all
  three at the heads their verdicts name. So the owner has merged eleven of the
  first fourteen reviewed pull requests, ten after a no-land and #54 after the
  first `land`. The other three, nix-config#193, #194 and #197, read `BEHIND`
  then. Within a minute of merging #54 the owner approved the plans of
  bank-focus#24 and jakob1379.github.io#48, both findings with plans the agent
  posted itself. The 11:28 UTC run's two build runs opened bank-focus#30 and
  jakob1379.github.io#55 from them, in 25 minutes together, with nothing outside
  the plans. Both read `CLEAN`, and the 12:28 UTC run moved their cards to In
  Review. The next run gave bank-focus#30, the older push of the two, the
  fifteenth review run. It took 13 minutes, there was no feedback to answer, and
  it converged after one round with no fix. The verdict was `land` with `clean`,
  the second land, and a shadow verdict too. Unlike #54, #30 passes every rule
  before the land topic: on that run's snapshot `land_block` holds it as
  `shadow` (rule 16), and with the topic only the 24-hour delay would be left.
  The next plan listed it in `greenlit` as `shadow`. That run gave
  jakob1379.github.io#55 the sixteenth review run. It took 6 minutes, there was
  no feedback to answer, and it converged after one round with no finding. The
  verdict was no-land `insufficient_tests`, a shadow verdict too: the patch
  fixes a bug by deleting a command, and the approved plan says to add no test.
  The report says a test would not make it land, because removing a working
  command is `not_trivial`. It also changes `pyproject.toml`, so the gate would
  hold it like #54 even with a `land` and the land topic. So the owner merges
  it. That afternoon the owner merged bank-focus#30 at 14:41 UTC and #55 at
  17:47, both at the heads their verdicts name, and nix-config#197 at 14:49,
  eight minutes after merging `main` into its branch. So the owner has merged
  fourteen of the sixteen reviewed pull requests, twelve after a no-land and two
  after a `land`. The other two, nix-config#193 and #194, read `DIRTY` once #197
  had merged: all three edited the `tests/` lines of `README.md`, the only
  conflict in either. A conflict did not make a review run due then, so no run
  resolved it. At 21:16 UTC, outside any hourly run, `main` was merged into both
  branches, with one shared `tests/` sentence that names no test. Both read
  `CLEAN` since, and they merge cleanly with each other. The new heads made both
  due a second review run. The 22:34 UTC run gave #193 its second, the
  seventeenth review run and the first second round on any pull request. It took
  15 minutes, there was no feedback to answer, and it converged after one round
  with no Critical or Important finding and no code change. The verdict was
  no-land `not_trivial`, a shadow verdict too: the patch fixes three causes and
  adds settings. The first round's `off_plan` did not come back: this time the
  verdict reviewer found nothing outside the diagnosis. The run corrected one
  line of the PR body, on the message yazi shows while its flavor is missing. It
  asked the owner to merge it, then delete the three `theme.templates` lines
  from noctalia's `settings.toml` on amd. The 23:28 UTC run gave #194 its
  second, the eighteenth review run. It took 10 minutes, there was no feedback
  to answer, and it converged after one full review with no fix round and
  nothing pushed. The verdict was no-land `insufficient_tests` again, a shadow
  verdict too, for the same reason as in round one: no test fails without the
  removal of `wallpaper.directory`. The report says a test for it would only
  change the reason to `not_trivial`, because the pull request holds three
  separate changes, and that another review of the same change would most likely
  end the same way. No reviewer found a fault in the changes, so the owner
  decides on merging it. Both pull requests read `CLEAN` after the run. The
  owner merged #193 at 12:26 UTC on 2026-12-28, at the head its second verdict
  names. So the owner has merged fifteen of the sixteen reviewed pull requests,
  thirteen after a no-land and two after a `land`. #194 read `BEHIND` after
  that, with no conflict. At 11:56 UTC on 2026-12-30 the owner pushed it
  rebased, with two commits of their own on top, and merged it nine minutes
  later. The new head made it due a third review run, but no hourly run came in
  between, so no verdict names the head that was merged. So the owner has merged
  all sixteen reviewed pull requests, fourteen after a no-land and two after a
  `land`, and no agent pull request was open then. The 13:28 UTC run that day
  opened the next three, br18#93, #94 and #95, with the first build runs in that
  repo. They built the plans of br18#37, #38 and #39, all findings with plans
  the agent posted itself, in 43 minutes together. They are also the first build
  runs since backlog-agent#12 told children to keep the agent's open pull
  requests mergeable in any order. All three add tests to
  `tests/test_regenerate_docs.py`, and #94 and #95 put theirs where they merge
  cleanly with the ones opened before. After the run each two of the three
  merged with no conflict, and all three read `CLEAN`. Each changes a file under
  `scripts/`, so the gate would hold it as a protected path (rule 14) even with
  a `land` verdict and the land topic, which br18 does not have. So the owner
  merges them. The 14:28 UTC run moved their cards to In Review and built the
  plans of br18#40, #41 and #42, as #97, #98 and #99, in 55 minutes together.
  These are findings with the agent's own plans too. #98 and #99 each add one
  small thing their plan does not name, and say so on the issue: a check of the
  primary button in the new test, and the repair of a link to a heading that is
  gone. After the run all six read `CLEAN`, each two of them merged with no
  conflict, and so did all six together. #97 edits the workflow and #99 a file
  under `scripts/`, so rule 14 would hold both as well. #98 changes only a
  stylesheet and a test, no protected path, so of the six it is the only one
  that rule would let through. #97 makes the required `build-docs` job run the
  tests in `tests/`, so a flaky test there can hold any pull request once it
  merges. The plan of jakob1379.github.io#48 and the body of #55 also ask the
  owner to switch the Pages source to GitHub Actions, which is not needed: the
  Pages API already reads `build_type: workflow`. On 2026-11-28, before #3
  merged, the owner tested the land gate live in `backlog-agent-land-test`: #2,
  #4 and #6 there carry verdicts written by hand, with no review run, and were
  merged, and #7 reverted #6. Still unverified: whether the token can resolve a
  review thread, how the auto mode classifier treats the `land` command (it has
  refused a child's immediate merge), and whether `mergeStateStatus` reads
  `CLEAN` on each of the owner's rulesets. It does on nix-config's, which
  requires two checks and an up-to-date branch: #193 and #194 both read `CLEAN`
  with the App's token on 2026-12-24. Both read `BEHIND` a day later, once
  `main` had moved. So in a repo that requires an up-to-date branch, any commit
  to the default branch during the 24-hour delay holds the pull request as
  `merge state behind` until someone updates its branch, and the new head then
  needs a new verdict. Canvas-Code-Correction's ruleset requires two checks and
  no up-to-date branch, and #259 and #260 read `CLEAN` there on 2026-12-26, as
  opigen#47 and #48 did, and as bank-focus#29 and jakob1379.github.io#54 did
  that evening, whose rulesets also require checks and no up-to-date branch.
  find-with-ar#13, #14 and #15 read `UNSTABLE` that day: their required check is
  green, but the `connected` job, which is not required, has failing tests and
  runs into its 30-minute limit, as it does on `main` (find-with-ar#11). Until
  that job passes or is gone, the gate holds each pull request there as
  `merge state unstable`, and no review run there can end `land`: `CHILD.md`
  sets no-land `build_or_ci_risk` for a job still red on the head. In a repo
  where it never reads `CLEAN`, the gate holds every pull request as
  `merge state <state>`. `CLEAN` alone is not enough: name-ranking#16 and #17
  read `CLEAN` that day with no check run on them, since its ruleset requires no
  checks and its only workflow runs on pushes to `main`. The gate holds a pull
  request there as `checks none`, also with the land topic, until the owner adds
  a required check.
