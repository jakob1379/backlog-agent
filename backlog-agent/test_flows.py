import contextlib
import copy
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import backlog
import linear
import test_backlog as t

ISSUE, PR, DEPENDENCY = 1, 12, 7
CARD = f"card-{ISSUE}"
OUTCOMES = {
    "triage": [
        "fix-pending",
        "needs-approval",
        "needs-repro",
        "unable-to-fix",
        "not-actionable",
        "blocked",
        "failed",
    ],
    "build": ["fix-pending", "blocked", "failed"],
    "review": ["land", "no-land", "failed"],
    "pr": ["done", "blocked", "failed"],
}
TRANSIENT = ("lands ", "daily limit", "default branch pending")


REVIEWED = (
    ("hour",),
    ("finish", f"o/r#{ISSUE}:triage", "fix-pending"),
    ("hour",),
    ("hour",),
)


def place(key):
    return backlog.thread_for(key) or ("", 0, "")


class Crash(BaseException):
    pass


class World:
    """GitHub, the board and the owner around the real commands of one hourly run."""

    def __init__(self, root, lane, land=True, faults=1):
        self.faults = faults
        self.root = Path(root)
        self.now = t.NOW
        self.lane = lane
        self.topics = [backlog.LAND_TOPIC] if land else []
        self.s: dict = {
            "issue": {"open": lane == "issue", "reason": None, "by": None, "at": None},
            "prs": {},
            "card": t.asked(ISSUE),
            "comments": [],
            "ids": 100,
            "fault": None,
            "faults": 0,
            "idle": 0,
        }
        if lane == "dependency":
            self.open_pr(DEPENDENCY)
        scanned = {"at": self.at(), "until": self.at(), "head": "m1"}
        ledger = {**t.empty(), "scans": {"o/r": scanned}}
        (self.root / "ledger.json").write_text(json.dumps(ledger))

    def save(self):
        work = self.root / "work"
        files = {f.name: f.read_text() for f in work.glob("*")} if work.exists() else {}
        ledger = self.root / "ledger.json"
        return (
            copy.deepcopy(self.s),
            self.now,
            ledger.read_text() if ledger.exists() else None,
            files,
        )

    def restore(self, saved):
        state, self.now, ledger, files = saved
        self.s = copy.deepcopy(state)
        (self.root / "ledger.json").unlink(missing_ok=True)
        if ledger:
            (self.root / "ledger.json").write_text(ledger)
        work = self.root / "work"
        work.mkdir(exist_ok=True)
        for f in work.glob("*"):
            f.unlink()
        for name, text in files.items():
            (work / name).write_text(text)

    def ledger(self):
        path = self.root / "ledger.json"
        return json.loads(path.read_text()) if path.exists() else t.empty()

    def at(self):
        return self.now.isoformat()

    def say(self, number, login, body):
        self.s["ids"] += 1
        self.s["comments"].append(
            {
                "id": self.s["ids"],
                "number": number,
                "login": login,
                "body": body,
                "at": self.at(),
            }
        )
        return self.s["ids"]

    def open_pr(self, number):
        head = f"{len(self.s['prs']) + 1:x}" * 40
        self.s["prs"][str(number)] = {
            "state": "OPEN",
            "head": head,
            "pushed": self.at(),
            "opened": self.at(),
            "at": None,
            "merge": None,
            "review": False,
        }

    def move_card(self, to, actor):
        c = self.s["card"]
        c["history"].append(t.moved(c["status"], to, actor, self.at()))
        c["status"] = to

    def close_issue(self, reason, by=None, actor="other"):
        if not self.s["issue"]["open"]:
            return
        self.s["issue"] = {"open": False, "reason": reason, "by": by, "at": self.at()}
        to = "Done" if reason == "COMPLETED" else "Canceled"
        if self.s["card"]["status"] != to:
            self.move_card(to, actor)

    def close_pr(self, number, merged):
        p = self.s["prs"][str(number)]
        p.update(state="MERGED" if merged else "CLOSED", at=self.at())
        if merged:
            p["merge"] = "e" * 40
            if number == PR:
                self.close_issue("COMPLETED", number)

    def node_of(self, number):
        p = self.s["prs"][str(number)]
        dependency = number == DEPENDENCY
        return {
            **t.pr_node(
                number,
                "dependabot" if dependency else backlog.AGENT,
                closes=() if dependency else (ISSUE,),
            ),
            "headRefOid": p["head"],
            "createdAt": p["opened"],
            "labels": {"nodes": [{"name": "needs-review"}] if p["review"] else []},
        }

    def said_on(self, number):
        kinds = {backlog.AGENT: "Bot"}
        return [
            {
                "author": {
                    "login": c["login"],
                    "__typename": kinds.get(c["login"], "User"),
                },
                "createdAt": c["at"],
                "lastEditedAt": None,
                "body": c["body"],
                "databaseId": c["id"],
            }
            for c in self.s["comments"]
            if c["number"] == number
        ]

    def ended(self, number):
        if str(number) in self.s["prs"]:
            p = self.s["prs"][str(number)]
            return {
                "closed": p["state"] != "OPEN",
                "closedAt": p["at"],
                "url": f"https://github.com/o/r/pull/{number}",
                "mergeCommit": p["merge"] and {"oid": p["merge"]},
            }
        i = self.s["issue"]
        closer = i["by"] and {
            "url": f"https://github.com/o/r/pull/{i['by']}",
            "mergeCommit": {"oid": self.s["prs"][str(i["by"])]["merge"]},
        }
        return {
            "closed": not i["open"],
            "closedAt": i["at"],
            "stateReason": i["reason"],
            "timelineItems": {"nodes": [] if i["open"] else [{"closer": closer}]},
        }

    def write(self, line, body):
        fault = self.s["fault"]
        if fault == "crash":
            self.s["fault"] = None
            raise Crash
        if fault == "refused":
            return t.gh_error("gh: HTTP 502: Bad Gateway")
        if edited := re.search(r"issues/comments/(\d+)", line):
            found = [c for c in self.s["comments"] if c["id"] == int(edited[1])]
            if not found:
                return t.gh_error("gh: Not Found (HTTP 404)")
            found[0]["body"] = body
            made = found[0]["id"]
        else:
            number = re.search(r"issues/(\d+)/comments", line)
            assert number
            made = self.say(int(number[1]), backlog.AGENT, body)
        if fault == "killed":
            self.s["fault"] = None
            raise Crash
        return t.gh_error("gh: HTTP 502: timed out") if fault else {"id": made}

    def answer(self, cmd, **_):
        line = " ".join(cmd)
        reply = self.reply(cmd, line)
        if isinstance(reply, subprocess.CompletedProcess):
            return reply
        return subprocess.CompletedProcess(cmd, 0, json.dumps(reply), "")

    def reply(self, cmd, line):
        body = [a for a in cmd if a.startswith("body=@")]
        number = int(m[1]) if (m := re.search(r"-F number=(\d+)", line)) else None
        if body:
            return self.write(line, Path(body[0][6:]).read_text())
        if "pr merge" in line:
            self.close_pr(int(cmd[3]), merged=True)
            return {}
        if backlog.REPOS in line or "nodes(ids:" in line:
            issue = {
                "number": ISSUE,
                "title": "t",
                "body": "b",
                "createdAt": "2026-09-01T00:00:00Z",
                "author": {"login": t.OWNER},
                "labels": {"nodes": []},
                "comments": {"nodes": self.said_on(ISSUE)},
            }
            replies = t.installed(
                t.repo_node(
                    topics=self.topics,
                    prs=[
                        self.node_of(int(n))
                        for n, p in self.s["prs"].items()
                        if p["state"] == "OPEN"
                    ],
                    issues=[issue] if self.s["issue"]["open"] else [],
                )
            )
            return next(r for needle, r in replies.items() if needle in line)
        if "history(" in line:
            return t.history()
        if "closedAt" in line:
            found = self.ended(number)
            return {"data": {"repository": {"issueOrPullRequest": found}}}
        if "databaseId" in line:
            found = {"comments": {"nodes": self.said_on(number)}}
            return {"data": {"repository": {"issueOrPullRequest": found}}}
        if "pullRequest(number" in line:
            p = self.s["prs"][str(number)]
            return t.pull(
                comments=self.said_on(number),
                headRefOid=p["head"],
                state=p["state"],
                mergeCommit=p["merge"] and {"oid": p["merge"]},
                commits={"nodes": [{"commit": {"committedDate": p["pushed"]}}]},
            )
        if "rules/branches" in line:
            return t.REQUIRES_CI
        if "check-runs" in line:
            return t.check_runs()
        if "/status" in line:
            return {"statuses": []}
        if "/files" in line:
            return [{"filename": "a.py"}]
        if line == "gh api repos/o/r":
            return {"default_branch": "main", "topics": self.topics}
        raise AssertionError(f"unexpected gh call: {line[:200]}")

    def board(self):
        return {"statuses": [], "cards": [copy.deepcopy(self.s["card"])]}

    def run(self, *argv):
        out = io.StringIO()
        with (
            mock.patch.object(sys, "argv", ["backlog.py", *map(str, argv)]),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
            contextlib.suppress(Crash),
        ):
            backlog.main()
        return out.getvalue()

    def running(self):
        return {
            k: e
            for k, e in self.ledger()["tasks"].items()
            if e["status"] == "running" and e["task_id"]
        }

    def race(self, name, *args):
        self.hour(lambda: getattr(self, name)(*args))

    def hour(self, meanwhile=None):
        idle = not self.running()
        self.s["idle"] = min(self.s["idle"] + 1, 3) if idle else 0
        self.now += timedelta(hours=25 if idle else 1)
        snapshot, decided = self.root / "c.json", self.root / "plan.json"
        snapshot.write_text(self.run("collect"))
        if meanwhile:
            meanwhile()
        decided.write_text(self.run("plan", snapshot, "th"))
        result = json.loads(decided.read_text())
        for op in result["card_ops"]:
            if op["op"] == "create" or op["card"] != CARD:
                continue
            if self.s["card"]["status"] != op["to"]:
                self.move_card(op["to"], "agent")
            if op["op"] == "close":
                reason = "COMPLETED" if op["to"] == "Done" else "NOT_PLANNED"
                self.close_issue(reason)
        if result["lands"]:
            self.run("land", snapshot, decided)
        for task in result["dispatch"]:
            self.run("start", task["key"], "task")
        return result

    def finish(self, key, status):
        self.now += timedelta(minutes=20)
        kind = place(key)[2]
        note = status
        if status in ("needs-approval", "needs-repro", "unable-to-fix"):
            self.say(ISSUE, backlog.AGENT, f"{backlog.AGENT_MARKER}\n{status}")
        if status == "fix-pending":
            if str(PR) not in self.s["prs"]:
                self.open_pr(PR)
            note = f"https://github.com/o/r/pull/{PR}"
        if kind == "review":
            reason = {"land": "clean", "no-land": "not_trivial"}.get(status, "crashed")
            note = f"{reason} {self.s['prs'][str(PR)]['head']}"
        if kind == "pr" and status == "done":
            self.s["prs"][str(DEPENDENCY)]["review"] = True
        self.s["idle"] = 0
        backlog.report_path(self.root / "work", key).write_text(f"report: {status}")
        self.run("finish", key, status, note, "--task", "task")

    def owner(self, act):
        self.now += timedelta(minutes=5)
        self.s["idle"] = 0
        if act == "approve":
            self.move_card("Approved", "owner")
        elif act == "cancel":
            self.close_issue("NOT_PLANNED", actor="owner")
        elif act == "reply":
            self.say(ISSUE, t.OWNER, "here is more")
        elif act == "close issue":
            self.close_issue("COMPLETED", actor="owner")
        elif act == "reopen issue":
            self.s["issue"] = {"open": True, "reason": None, "by": None, "at": None}
            self.move_card("Needs triage", "owner")
        elif act == "comment on PR":
            self.say(PR, t.OWNER, "please rename this")
        elif act == "push":
            p = self.s["prs"][str(PR)]
            p.update(head=f"{int(p['head'][0], 16) + 1:x}" * 40, pushed=self.at())

    def pr(self, number, act):
        self.now += timedelta(minutes=5)
        self.s["idle"] = 0
        if act == "reopen":
            self.s["prs"][str(number)].update(state="OPEN", at=None)
        else:
            self.close_pr(number, merged=act == "merge")

    def github(self, fault):
        self.s["faults"] += 1
        if fault == "deleted":
            self.s["comments"] = [
                c for c in self.s["comments"] if backlog.STATUS_MARKER not in c["body"]
            ]
        else:
            self.s["fault"] = fault

    def moves(self):
        yield ("hour",)
        for move in self.acts():
            yield move
            if move[0] != "github":
                yield "race", *move

    def acts(self):
        for key in self.running():
            for status in OUTCOMES[place(key)[2]]:
                yield "finish", key, status
        status, issue = self.s["card"]["status"], self.s["issue"]
        if issue["open"]:
            yield "owner", "close issue"
            if status == "Needs approval":
                yield "owner", "approve"
                yield "owner", "cancel"
            if status == "Needs info":
                yield "owner", "reply"
        elif self.lane == "issue":
            yield "owner", "reopen issue"
        for number, p in self.s["prs"].items():
            if p["state"] == "OPEN":
                yield "pr", int(number), "merge"
                yield "pr", int(number), "close"
                if int(number) == PR and p["head"] < "4":
                    yield "owner", "push"
                    yield "owner", "comment on PR"
            elif p["state"] == "CLOSED":
                yield "pr", int(number), "reopen"
        if self.s["faults"] < self.faults:
            for fault in ("refused", "lost", "crash", "killed"):
                yield "github", fault
            if any(backlog.STATUS_MARKER in c["body"] for c in self.s["comments"]):
                yield "github", "deleted"

    def step(self, move):
        name, *args = move
        before = copy.deepcopy(self.s)
        result = getattr(self, name)(*args)
        if (
            name != "github"
            and self.s["comments"] != before["comments"]
            or name in ("hour", "race", "finish")
            and before["fault"] == "refused"
        ):
            self.s["fault"] = None
        wrong = list(self.wrong(before, result if name == "hour" else None))
        if name == "finish" and not before["fault"]:
            wrong += self.unfinished(*args)
        return wrong

    def unfinished(self, key, status):
        number = place(key)[1]
        (body,) = self.status_of(number) or [""]
        if 'work"' in body:
            yield f"#{number} still shows work after its run ended {status}"
        ended = self.ledger()["threads"][f"o/r#{number}"].get("ended")
        if status == "land" and not ended and "Lands no" not in body:
            yield f"#{number} does not say when it lands right after its verdict"

    def status_of(self, number):
        return [
            c["body"]
            for c in self.s["comments"]
            if c["number"] == number and c["body"].startswith(backlog.STATUS_MARKER)
        ]

    def wrong(self, before, result):
        """What a reader of the status comments would find false."""
        ledger = self.ledger()
        for number in (ISSUE, PR, DEPENDENCY):
            bodies = self.status_of(number)
            if len(bodies) > 1:
                yield f"#{number} has {len(bodies)} status comments"
            if result is None or before["fault"] or not bodies:
                continue
            body = bodies[-1]
            robot = re.findall(r'alt="\w+, (\w+)"', body)[0]
            headline = next(ln for ln in body.splitlines() if ln.startswith("**"))
            asks = "**Your move:**" in body
            shown = f"#{number} shows {robot} {headline}" + " and asks" * asks
            tasks = {k: e for k, e in ledger["tasks"].items() if place(k)[1] == number}
            if number == ISSUE:
                ended = not before["issue"]["open"] and not self.s["issue"]["open"]
                merged = bool(before["issue"]["by"])
                moved_on = before["issue"]["open"] != self.s["issue"]["open"]
            else:
                state = self.s["prs"][str(number)]["state"]
                ended, merged, moved_on = state != "OPEN", state == "MERGED", False
            if ended:
                if asks or robot in ("work", "wait", "alarm"):
                    yield f"{shown}, but it is closed"
                if merged and "anded as" not in headline:
                    yield f"{shown}, but it landed"
                if not merged and "anded as" in headline:
                    yield f"{shown}, but nothing landed"
                if "<details open>" in body:
                    yield f"{shown}, with its report unfolded after the end"
                continue
            if moved_on:
                continue
            if any(e["status"] == "running" for e in tasks.values()):
                if robot != "work" or asks:
                    yield f"{shown}, but a child is working"
                continue
            if robot == "work":
                yield f"{shown}, but no child is working"
            if "anded as" in headline or "losed" in headline:
                yield f"{shown}, but it is open"
            if number == ISSUE:
                status = self.s["card"]["status"]
                if asks != (status in ("Needs approval", "Needs info")):
                    yield f"{shown}, but its card is in {status}"
            elif number == PR and tasks:
                (entry,) = tasks.values()
                held = [g["why"] for g in result["greenlit"] if g["pr"] == number]
                lands = entry["status"] == "land" and (
                    not held or held[0].startswith(TRANSIENT)
                )
                if entry["status"] == "land" and lands != ("Lands no" in body):
                    yield f"{shown}, but the land gate says {held}"
                if not asks and entry["status"] != "failed":
                    yield f"{shown}, but the pull request waits on the owner"
            elif number == DEPENDENCY and self.s["prs"][str(number)]["review"]:
                if not asks:
                    yield f"{shown}, but the pull request waits on the owner"

    def key(self):
        ledger = self.ledger()
        prs = self.s["prs"]
        tasks = {
            k: (
                e["status"],
                e["attempts"],
                bool(e["task_id"]),
                str(PR) in prs and e.get("head") == prs[str(PR)]["head"],
                bool(e.get("offered")),
                bool(e.get("tried")),
            )
            for k, e in ledger["tasks"].items()
        }
        threads = {
            k: {
                **{f: v for f, v in th.items() if f not in ("runs", "report")},
                "comment": bool(th["comment"]),
                "last": th["runs"] and th["runs"][-1]["status"],
            }
            for k, th in ledger.get("threads", {}).items()
        }
        said = [
            (c["number"], c["login"], c["body"].splitlines()[3:4])
            for c in self.s["comments"]
        ]
        world = {
            **self.s,
            "comments": sorted(map(str, said[-4:])),
            "ids": 0,
            "card": (self.s["card"]["status"], self.s["card"]["history"][-1]["actor"]),
        }
        text = json.dumps([tasks, threads, world], sort_keys=True, default=str)
        return re.sub(r"20\d\d-\d\d-\d\d[T ][\d:.]+(\+00:00|Z)?", "", text)


def explore(lane, depth, land=True, start=(), faults=1):
    """Every order of events up to `depth`; states already seen are not expanded again."""
    found, seen, steps = {}, set(), 0
    with tempfile.TemporaryDirectory() as d:
        world = World(d, lane, land, faults)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return world.now

        with (
            mock.patch("subprocess.run", side_effect=world.answer),
            mock.patch("time.sleep"),
            mock.patch("gettext.find", return_value=None),
            mock.patch.object(linear, "board", world.board),
            mock.patch.object(linear, "CLIENT", Path(d)),
            mock.patch.object(backlog, "LEDGER", Path(d, "ledger.json")),
            mock.patch.object(backlog, "WORK", Path(d, "work")),
            mock.patch.object(backlog, "datetime", Clock),
        ):
            for move in start:
                assert move in list(world.moves()), (move, list(world.moves()))
                for problem in world.step(move):
                    found.setdefault(problem, list(start))
            queue = deque([(world.save(), [])])
            while queue:
                saved, path = queue.popleft()
                world.restore(saved)
                for move in list(world.moves()):
                    world.restore(saved)
                    steps += 1
                    for problem in world.step(move):
                        found.setdefault(problem, [*start, *path, move])
                    key = world.key()
                    if key not in seen and len(path) + 1 < depth:
                        seen.add(key)
                        queue.append((world.save(), [*path, move]))
    return found, len(seen), steps


class FlowTest(unittest.TestCase):
    def test_no_order_of_events_leaves_a_status_comment_false_or_doubled(self):
        for lane, depth, land, start in [
            ("dependency", 3, True, ()),
            ("issue", 3, True, ()),
            ("issue", 3, True, REVIEWED),
            ("issue", 2, False, REVIEWED),
        ]:
            with self.subTest(lane, land=land, start=len(start)):
                problems, states, _ = explore(lane, depth, land, start)
                self.assertGreater(states, 15)
                self.assertEqual(problems, {})


if __name__ == "__main__":
    lane, depth = sys.argv[1], int(sys.argv[2])
    begin = REVIEWED if "--pr" in sys.argv else ()
    problems, states, steps = explore(lane, depth, "--shadow" not in sys.argv, begin, 2)
    print(f"{states} states, {steps} steps, {len(problems)} problems")
    for problem, path in problems.items():
        print(f"\n{problem}\n   " + " > ".join(" ".join(map(str, m)) for m in path))
