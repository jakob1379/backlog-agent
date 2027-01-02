import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from datetime import UTC, datetime, timedelta
from email.message import Message
from pathlib import Path
from unittest import mock

import backlog
import linear
from backlog import (
    covering_pr,
    finish,
    is_major,
    plan,
    required_state,
    start,
    used_today,
)

NOW = datetime(2026, 10, 21, 12, tzinfo=UTC)


def empty():
    return {"tasks": {}, "starts": [], "cap_announced": None}


class LedgerTest(unittest.TestCase):
    def test_start_counts_attempts_and_starts(self):
        L = empty()
        start(L, "o/r#1", "t1", NOW)
        finish(L, "o/r#1", "failed", "x", NOW)
        start(L, "o/r#1", "t2", NOW)
        self.assertEqual(L["tasks"]["o/r#1"]["attempts"], 2)
        self.assertEqual(L["tasks"]["o/r#1"]["status"], "running")
        self.assertEqual(L["tasks"]["o/r#1"]["task_id"], "t2")
        self.assertEqual(len(L["starts"]), 2)

    def test_first_failure_stays_failed(self):
        L = empty()
        start(L, "o/r#1", "t1", NOW)
        self.assertEqual(finish(L, "o/r#1", "failed", "boom", NOW), "failed")

    def test_second_failure_becomes_blocked(self):
        L = empty()
        start(L, "o/r#1", "t1", NOW)
        finish(L, "o/r#1", "failed", "boom", NOW)
        start(L, "o/r#1", "t2", NOW)
        self.assertEqual(finish(L, "o/r#1", "failed", "boom again", NOW), "blocked")
        self.assertEqual(L["tasks"]["o/r#1"]["status"], "blocked")

    def test_daily_cap_uses_copenhagen_day(self):
        L = empty()
        L["starts"] = ["2026-10-21T23:30:00+00:00"]
        self.assertEqual(used_today(L, datetime(2026, 10, 22, 8, tzinfo=UTC)), 1)
        self.assertEqual(used_today(L, datetime(2026, 10, 21, 20, tzinfo=UTC)), 0)

    def test_starts_older_than_two_days_are_trimmed_on_start(self):
        L = empty()
        L["starts"] = ["2026-10-18T12:00:00+00:00", "2026-10-20T12:00:00+00:00"]
        start(L, "o/r#1", "t1", NOW)
        self.assertEqual(L["starts"], ["2026-10-20T12:00:00+00:00", NOW.isoformat()])


def alert(
    package="urllib3",
    severity="high",
    covered_by_pr=None,
    created_at="2026-10-01T00:00:00Z",
):
    return {
        "ghsa": f"GHSA-{package}-{severity}",
        "severity": severity,
        "ecosystem": "pip",
        "package": package,
        "range": "< 2.5.0",
        "first_patched": "2.5.0",
        "created_at": created_at,
        "covered_by_pr": covered_by_pr,
    }


def pr(
    number,
    checks="red",
    created_at="2026-10-01T00:00:00Z",
    major=False,
    labels=(),
    mergeable="MERGEABLE",
):
    return {
        "number": number,
        "title": f"Bump x {number}",
        "created_at": created_at,
        "labels": list(labels),
        "mergeable": mergeable,
        "auto_merge_since": None,
        "checks": checks,
        "major": major,
    }


def repo(name="o/r", has_ci=True, main="green", prs=(), alerts=()):
    return {
        "repo": name,
        "has_ci": has_ci,
        "main": main,
        "default_branch": "main",
        "prs_cut": False,
        "prs": list(prs),
        "alerts": list(alerts),
    }


def cands(*repos, needs_review_open=0):
    return {
        "generated": NOW.isoformat(),
        "needs_review_open": needs_review_open,
        "repos": list(repos),
    }


def keys(result):
    return [t["key"] for t in result["dispatch"]]


class PlanTest(unittest.TestCase):
    def test_alert_covered_by_pr_is_not_a_task(self):
        c = cands(
            repo(alerts=[alert("urllib3", covered_by_pr=7), alert("idna")], prs=[pr(7)])
        )
        result = plan(c, empty(), NOW)
        self.assertNotIn("o/r:dep:pip:urllib3", keys(result))
        self.assertIn("o/r:dep:pip:idna", keys(result))

    def test_package_names_group_case_and_separator_insensitively(self):
        c = cands(
            repo(
                alerts=[
                    alert("GitPython"),
                    alert("gitpython"),
                    alert("pydantic_settings"),
                ]
            )
        )
        result = plan(c, empty(), NOW)
        self.assertEqual(
            sorted(keys(result)),
            ["o/r:dep:pip:gitpython", "o/r:dep:pip:pydantic-settings"],
        )

    def test_red_main_holds_pr_tasks_not_alert_tasks(self):
        c = cands(repo(main="red", prs=[pr(3)], alerts=[alert()]))
        result = plan(c, empty(), NOW)
        self.assertEqual(sorted(keys(result)), ["o/r:dep:pip:urllib3", "o/r:fix-main"])
        self.assertEqual(result["held"], ["o/r#3"])

    def test_red_pr_is_a_task_when_main_green(self):
        result = plan(cands(repo(prs=[pr(3)])), empty(), NOW)
        self.assertEqual(keys(result), ["o/r#3"])
        self.assertEqual(result["dispatch"][0]["pr"], 3)

    def test_green_pr_younger_than_2h_is_dropped_older_is_stuck(self):
        young = pr(1, checks="green", created_at="2026-10-21T11:00:00+00:00")
        old = pr(2, checks="green", created_at="2026-10-21T09:00:00+00:00")
        armed = {
            **pr(3, checks="green", created_at="2026-10-01T00:00:00Z"),
            "auto_merge_since": "2026-10-21T11:30:00+00:00",
        }
        conflicting = pr(4, checks="pending", mergeable="CONFLICTING")
        pending = pr(5, checks="pending")
        result = plan(
            cands(repo(prs=[young, old, armed, conflicting, pending])), empty(), NOW
        )
        self.assertEqual(sorted(keys(result)), ["o/r#2", "o/r#4"])

    def test_labelled_prs_are_dropped(self):
        prs = [pr(1, labels=["needs-review"]), pr(2, labels=["agent:blocked"])]
        self.assertEqual(keys(plan(cands(repo(prs=prs)), empty(), NOW)), [])

    def test_no_ci_repo_prs_are_tasks_until_labelled(self):
        prs = [pr(1, checks=None), pr(2, checks=None, labels=["needs-review"])]
        alerts = [alert("urllib3", covered_by_pr=1), alert("idna", "low")]
        c = cands(repo(has_ci=False, main=None, prs=prs, alerts=alerts))
        result = plan(c, empty(), NOW)
        self.assertEqual(keys(result), ["o/r#1", "o/r:dep:pip:idna"])
        self.assertFalse(result["dispatch"][0]["has_ci"])

    def test_rank_order(self):
        c = cands(
            repo("o/high", main="red", alerts=[alert("a", "high")]),
            repo("o/low", alerts=[alert("b", "low")]),
            repo(
                "o/prs",
                prs=[
                    pr(2, created_at="2026-10-05T00:00:00Z"),
                    pr(1, created_at="2026-10-02T00:00:00Z"),
                    pr(3, major=True, created_at="2026-09-01T00:00:00Z"),
                ],
            ),
            repo("o/plain-red", main="red"),
            {**repo("o/bare", has_ci=False, main=None), "add_ci": True},
            repo("o/bare-no-topic", has_ci=False, main=None),
        )
        result = plan(c, empty(), NOW)
        self.assertEqual(
            keys(result), ["o/high:dep:pip:a", "o/high:fix-main", "o/low:dep:pip:b"]
        )
        self.assertEqual(
            keys(result) + result["queued"],
            [
                "o/high:dep:pip:a",
                "o/high:fix-main",
                "o/low:dep:pip:b",
                "o/plain-red:fix-main",
                "o/prs#1",
                "o/prs#2",
                "o/prs#3",
                "o/bare:add-ci",
            ],
        )

    def test_pr_covering_critical_alert_ranks_first(self):
        c = cands(
            repo(
                prs=[pr(9)],
                alerts=[alert("x", "critical", covered_by_pr=9), alert("y", "medium")],
            )
        )
        self.assertEqual(keys(plan(c, empty(), NOW))[0], "o/r#9")

    def test_failed_is_retried_blocked_running_done_are_not(self):
        L = empty()
        for n, status in [(1, "failed"), (2, "blocked"), (3, "running"), (4, "done")]:
            start(L, f"o/r#{n}", f"t{n}", NOW)
            if status != "running":
                finish(L, f"o/r#{n}", status, "", NOW)
        result = plan(cands(repo(prs=[pr(1), pr(2), pr(3), pr(4)])), L, NOW)
        self.assertEqual(keys(result), ["o/r#1"])
        self.assertEqual(result["dispatch"][0]["attempt"], 2)

    def test_needs_review_cap_drops_no_ci_and_add_ci(self):
        c = cands(
            repo("o/noci", has_ci=False, main=None, alerts=[alert("a")]),
            repo("o/ci", alerts=[alert("b")]),
            {**repo("o/bare", has_ci=False, main=None), "add_ci": True},
            needs_review_open=5,
        )
        self.assertEqual(keys(plan(c, empty(), NOW)), ["o/ci:dep:pip:b"])
        c["needs_review_open"] = 3
        self.assertEqual(len(keys(plan(c, empty(), NOW))), 3)
        c["needs_review_open"] = 4
        self.assertEqual(len(keys(plan(c, empty(), NOW))), 2)
        L = empty()
        start(L, "o/noci:dep:pip:a", "t1", NOW)
        self.assertEqual(keys(plan(c, L, NOW)), ["o/ci:dep:pip:b"])

    def test_slots_respect_running_and_daily_cap(self):
        c = cands(repo(prs=[pr(n) for n in range(1, 6)]))
        L = empty()
        start(L, "x/y#1", "t1", NOW)
        start(L, "x/y#2", "t2", NOW)
        self.assertEqual(len(plan(c, L, NOW)["dispatch"]), 1)

        L = empty()
        L["starts"] = [NOW.isoformat()] * 100
        first = plan(c, L, NOW)
        second = plan(c, L, NOW)
        self.assertEqual((first["dispatch"], first["announce_cap"]), ([], True))
        self.assertEqual((second["dispatch"], second["announce_cap"]), ([], False))

    def test_resolved_and_stale_done(self):
        L = empty()
        for key in ["o/r#1", "o/r#2", "o/r#3"]:
            start(L, key, "t", NOW)
        finish(L, "o/r#1", "done", "", NOW)
        finish(
            L,
            "o/r#2",
            "done",
            "https://github.com/o/r/pull/9",
            datetime(2026, 10, 19, 11, tzinfo=UTC),
        )
        result = plan(cands(repo(prs=[pr(2)])), L, NOW)
        self.assertEqual(result["resolved"], ["o/r#1"])
        self.assertEqual(
            result["newly_blocked"],
            [{"key": "o/r#2", "note": "still open 48h after agent finished"}],
        )
        self.assertEqual(L["tasks"]["o/r#2"]["status"], "blocked")
        self.assertEqual(
            L["tasks"]["o/r#2"]["note"],
            "https://github.com/o/r/pull/9\nstill open 48h after agent finished",
        )
        self.assertEqual(sorted(L["tasks"]), ["o/r#2", "o/r#3"])

    def test_done_pr_still_red_2h_after_finish_is_blocked(self):
        L = empty()
        for key in ["o/r#1", "o/r#2", "o/r#3"]:
            start(L, key, "t", NOW)
            finish(L, key, "done", "", datetime(2026, 10, 21, 9, tzinfo=UTC))
        finish(L, "o/r#3", "done", "", datetime(2026, 10, 21, 11, tzinfo=UTC))
        c = cands(repo(prs=[pr(1), pr(2, checks="green"), pr(3)]))
        result = plan(c, L, NOW)
        self.assertEqual(
            result["newly_blocked"],
            [{"key": "o/r#1", "note": "still red 2h after agent finished"}],
        )
        self.assertEqual(L["tasks"]["o/r#2"]["status"], "done")
        self.assertEqual(L["tasks"]["o/r#3"]["status"], "done")

    def test_alert_opened_after_a_finished_task_started_reopens_it(self):
        L = empty()
        for package, status in [("a", "done"), ("b", "blocked"), ("c", "blocked")]:
            key = f"o/r:dep:pip:{package}"
            start(L, key, "t", datetime(2026, 10, 20, 12, tzinfo=UTC))
            finish(L, key, status, "stale", datetime(2026, 10, 20, 13, tzinfo=UTC))
        later = "2026-10-21T08:00:00Z"
        c = cands(
            repo(
                alerts=[
                    alert("a"),
                    alert("a", created_at=later),
                    alert("b", created_at=later),
                    alert("c"),
                ]
            )
        )
        result = plan(c, L, NOW)
        self.assertEqual(keys(result), ["o/r:dep:pip:a", "o/r:dep:pip:b"])
        self.assertEqual([t["attempt"] for t in result["dispatch"]], [1, 1])
        self.assertEqual(L["tasks"]["o/r:dep:pip:c"]["status"], "blocked")

    def test_blocked_alert_without_a_patch_reopens_once_every_fix_is_released(self):
        def seen(first, second, always):
            return cands(
                repo(
                    alerts=[
                        {**alert("a"), "first_patched": first},
                        {**alert("a"), "first_patched": second},
                        {**alert("b"), "first_patched": always},
                    ]
                )
            )

        a, b = "o/r:dep:pip:a", "o/r:dep:pip:b"
        dispatched = empty()
        self.assertEqual(keys(plan(seen(None, None, "3.0"), dispatched, NOW)), [a, b])
        recorded_before_the_rule = empty()
        for key in [a, b]:
            start(recorded_before_the_rule, key, "t", NOW)
        for L in [dispatched, recorded_before_the_rule]:
            for key in [a, b]:
                finish(L, key, "blocked", "", NOW)
            self.assertEqual(keys(plan(seen(None, None, "3.0"), L, NOW)), [])
            self.assertEqual(keys(plan(seen("3.0", None, "3.0"), L, NOW)), [])
            reopened = plan(seen("3.0", "3.0", "3.0"), L, NOW)
            self.assertEqual(keys(reopened), [a])
            self.assertEqual(reopened["dispatch"][0]["attempt"], 1)
            finish(L, a, "blocked", "", NOW)
            self.assertEqual(keys(plan(seen("3.0", "3.0", "3.0"), L, NOW)), [])

    def test_fix_released_while_the_child_ran_reopens_its_blocked_alert(self):
        L, key = empty(), "o/r:dep:pip:a"
        plan(cands(repo(alerts=[{**alert("a"), "first_patched": None}])), L, NOW)
        finish(L, key, "blocked", "", NOW)
        self.assertEqual(keys(plan(cands(repo(alerts=[alert("a")])), L, NOW)), [key])

    def test_done_task_of_a_repo_out_of_scope_is_dropped_but_not_resolved(self):
        L = empty()
        for key in ["gone/repo#9", "gone/repo#8:build", "gone/repo:dep:pip:urllib3"]:
            start(L, key, "t", NOW)
            finish(L, key, "done", "", NOW)
        self.assertEqual(plan(cands(repo()), L, NOW)["resolved"], [])
        self.assertEqual(L["tasks"], {})

    def test_done_item_still_open_but_not_a_task_is_not_resolved(self):
        L = empty()
        for key in ["o/r#1", "o/r:dep:pip:urllib3"]:
            start(L, key, "t", NOW)
            finish(L, key, "done", "", NOW)
        c = cands(
            repo(
                prs=[pr(1, labels=["needs-review"]), pr(2)],
                alerts=[alert(covered_by_pr=2)],
            )
        )
        self.assertEqual(plan(c, L, NOW)["resolved"], [])
        self.assertLessEqual({"o/r#1", "o/r:dep:pip:urllib3"}, set(L["tasks"]))

    def test_health_counts_dependency_and_main_state(self):
        L = empty()
        start(L, "o/a#9", "t", NOW)
        finish(L, "o/a#9", "blocked", "", NOW)
        c = cands(
            repo(
                "o/a", main="red", prs=[pr(9), pr(10)], alerts=[alert(covered_by_pr=9)]
            ),
            repo("o/b", main="pending"),
        )
        h = plan(c, L, NOW)["health"]
        self.assertEqual(h["unhandled_dependency"], 1)
        self.assertEqual(h["red_mains"], 1)
        self.assertEqual(h["pending_mains"], 1)

    def test_health_stale_queue_and_review_use_time_in_status(self):
        def card(i, status, hours, moved=True):
            at = (NOW - timedelta(hours=hours)).isoformat()
            return {
                "id": i,
                "identifier": i,
                "title": i,
                "status": status,
                "labels": [],
                "link": None,
                "created_at": (NOW - timedelta(days=30)).isoformat(),
                "history": [
                    {"from": "Backlog", "to": status, "actor": "owner", "at": at}
                ]
                if moved
                else [],
            }

        c = cands(repo())
        c["board"] = {
            "statuses": [],
            "cards": [
                card("a", "Needs triage", 25),
                card("b", "Approved", 23),
                card("c", "Needs triage", 1, moved=False),
                card("d", "In Review", 24 * 7 + 1),
                card("e", "In Review", 24 * 6),
            ],
        }
        h = plan(c, empty(), NOW)["health"]
        self.assertEqual(h["stale_queue"], 2)
        self.assertEqual(h["stale_review"], 1)

    def test_health_counts_topup_cards_waiting_for_approval(self):
        L = empty()
        c = snap(backlog_repo(issue(1), issue(2)), cards=[card(1), asked(2)])
        self.assertEqual(
            picked(plan(c, L, NOW)), [(2, "triage", "owner"), (1, "triage", "topup")]
        )
        for key in ["o/r#1:triage", "o/r#2:triage"]:
            finish(L, key, "needs-approval", "plan posted", NOW)
        c = snap(
            backlog_repo(issue(1), issue(2)),
            cards=[card(1, "Needs approval"), {**asked(2), "status": "Needs approval"}],
        )
        self.assertEqual(plan(c, L, NOW)["health"]["topup_waiting"], 1)
        L["origins"]["o/r#2"] = "finding"
        self.assertEqual(plan(c, L, NOW)["health"]["topup_waiting"], 2)

    def test_health_without_board_is_zero(self):
        h = plan(cands(repo()), empty(), NOW)["health"]
        self.assertEqual(
            (h["stale_queue"], h["topup_waiting"], h["stale_review"]), (0, 0, 0)
        )


OWNER = "o"


def issue(
    number, author=OWNER, created_at="2026-09-01T00:00:00Z", labels=(), comments=()
):
    return {
        "number": number,
        "title": f"Issue {number}",
        "author": author,
        "created_at": created_at,
        "labels": list(labels),
        "comments": list(comments),
    }


def comment(author, created_at, by_agent=False):
    return {"author": author, "created_at": created_at, "by_agent": by_agent}


def moved(frm, to, actor, at="2026-10-21T10:00:00Z"):
    return {"from": frm, "to": to, "actor": actor, "at": at}


def trail(*steps):
    forms = ["Backlog", *(to for to, _ in steps)]
    return [moved(frm, to, actor) for frm, (to, actor) in zip(forms, steps)]


def card(number, status="Backlog", history=(), labels=(), repo="o/r", type="issue"):
    return {
        "id": f"card-{number}",
        "identifier": f"JGA-{number}",
        "title": f"Issue {number}",
        "status": status,
        "labels": ["kind: backlog", f"repo: {repo.split('/')[1]}", *labels],
        "link": {"repo": repo, "number": number, "type": type},
        "created_at": "2026-09-01T00:00:00Z",
        "attachments": [f"att-{number}"],
        "history": list(history),
        "history_cut": False,
    }


def asked(number, **kw):
    return card(
        number, "Needs triage", [moved("Backlog", "Needs triage", "owner")], **kw
    )


def working(c):
    return {
        **c,
        "status": "In Progress",
        "history": c["history"] + [moved(c["status"], "In Progress", "agent")],
    }


def backlog_repo(*issues, name="o/r", prs=(), other_prs=()):
    return {**repo(name, prs=prs), "issues": list(issues), "other_prs": list(other_prs)}


def snap(*repos, cards=()):
    return {
        **cands(*repos),
        "owner": OWNER,
        "board": {"statuses": [], "cards": list(cards)},
    }


def mv(n, to, add=(), remove=()):
    return {
        "op": "move",
        "card": f"card-{n}",
        "to": to,
        "add_labels": list(add),
        "remove_labels": list(remove),
    }


def picked(result):
    return [(t["issue"], t["kind"], t["origin"]) for t in result["dispatch"]]


class TriagePlanTest(unittest.TestCase):
    def test_owner_move_starts_a_triage_run_even_on_an_untrusted_issue(self):
        c = snap(backlog_repo(issue(5, author="eve")), cards=[asked(5)])
        result = plan(c, empty(), NOW)
        self.assertEqual(
            result["dispatch"],
            [
                {
                    "key": "o/r#5:triage",
                    "kind": "triage",
                    "repo": "o/r",
                    "issue": 5,
                    "card": "card-5",
                    "origin": "owner",
                    "tier": 9,
                    "attempt": 1,
                }
            ],
        )
        self.assertEqual(result["card_ops"], [mv(5, "In Progress")])

    def test_untrusted_authors_start_nothing(self):
        c = snap(
            backlog_repo(
                issue(1, author="eve", created_at="2026-10-21T11:00:00Z"),
                issue(2, author="eve"),
                issue(3, author="dependabot[bot]"),
                issue(4, author="eve"),
            ),
            cards=[
                card(1),
                card(2, "Needs triage", [moved("Backlog", "Needs triage", "agent")]),
                card(3, "Needs triage", [moved("Backlog", "Needs triage", "other")]),
                card(4),
            ],
        )
        result = plan(c, empty(), NOW)
        self.assertEqual((result["dispatch"], result["card_ops"]), ([], []))

    def test_new_owner_issue_is_triaged_at_once_older_ones_are_not(self):
        c = snap(
            backlog_repo(
                issue(1, created_at="2026-10-21T11:00:00Z"),
                issue(2, created_at="2026-10-21T11:00:00Z"),
                issue(3),
                issue(4),
            ),
            cards=[
                card(1),
                card(2, history=[moved("Needs triage", "Backlog", "owner")]),
                card(3),
                card(4, "Needs approval"),
            ],
        )
        result = plan(c, empty(), NOW)
        self.assertEqual(picked(result), [(1, "triage", "owner")])
        self.assertEqual(
            result["card_ops"], [mv(1, "Needs triage"), mv(1, "In Progress")]
        )

    def test_an_issue_a_scan_filed_waits_for_the_topup(self):
        found = {**issue(1, created_at="2026-10-21T11:00:00Z"), "by_agent": True}
        c = snap(
            backlog_repo(found, issue(2)), cards=[card(1), card(2, "Needs approval")]
        )
        result = plan(c, empty(), NOW)
        self.assertEqual((result["dispatch"], result["card_ops"]), ([], []))

        c = snap(backlog_repo(found), cards=[card(1)])
        self.assertEqual(picked(plan(c, empty(), NOW)), [(1, "triage", "topup")])

    def test_topup_picks_security_then_bug_then_oldest_and_stops_at_three(self):
        issues = [
            issue(1, created_at="2026-01-01T00:00:00Z"),
            issue(2, created_at="2026-08-01T00:00:00Z", labels=["bug"]),
            issue(3, created_at="2026-09-01T00:00:00Z", labels=["security"]),
            issue(4, created_at="2026-02-01T00:00:00Z"),
            issue(
                5,
                created_at="2025-01-01T00:00:00Z",
                comments=[comment(OWNER, "2025-02-01T00:00:00Z", by_agent=True)],
            ),
            issue(6, author="eve", labels=["security"]),
        ]
        c = snap(backlog_repo(*issues), cards=[card(n) for n in range(1, 7)])
        result = plan(c, empty(), NOW)
        self.assertEqual(
            picked(result),
            [(3, "triage", "topup"), (2, "triage", "topup"), (1, "triage", "topup")],
        )
        self.assertEqual(
            [op["card"] for op in result["card_ops"] if op["to"] == "Needs triage"],
            ["card-3", "card-2", "card-1"],
        )

        c = snap(
            backlog_repo(*issues, issue(7)),
            cards=[card(n) for n in range(1, 7)] + [asked(7)],
        )
        self.assertEqual(
            picked(plan(c, empty(), NOW)),
            [(3, "triage", "topup"), (2, "triage", "topup"), (7, "triage", "owner")],
        )

    def test_topup_waits_while_a_plan_or_a_run_is_pending(self):
        pending = {
            "needs approval": (card(2, "Needs approval"), empty()),
            "approved": (
                card(2, "Approved", [moved("Backlog", "Approved", "owner")]),
                empty(),
            ),
            "running": (working(asked(2)), empty()),
        }
        start(pending["running"][1], "o/r#2:triage", "t", NOW)
        for name, (other, L) in pending.items():
            with self.subTest(name):
                c = snap(backlog_repo(issue(1), issue(2)), cards=[card(1), other])
                result = plan(c, L, NOW)
                self.assertNotIn("card-1", [op["card"] for op in result["card_ops"]])
                self.assertNotIn("o/r#1:triage", keys(result))

    def test_approval_only_counts_from_the_owner(self):
        c = snap(
            backlog_repo(*(issue(n) for n in range(1, 5))),
            cards=[
                card(1, "Approved", [moved("Needs approval", "Approved", "agent")]),
                card(2, "Approved", [moved("Needs approval", "Approved", "other")]),
                card(3, "Approved", [moved("Needs approval", "Approved", "owner")]),
                card(4, "Approved", [moved("Backlog", "Approved", "owner")]),
            ],
        )
        result = plan(c, empty(), NOW)
        self.assertEqual(picked(result), [(3, "build", "owner")])
        self.assertEqual(result["dispatch"][0]["tier"], 8)
        self.assertEqual(
            result["card_ops"],
            [mv(1, "Needs approval"), mv(2, "Needs approval"), mv(3, "In Progress")],
        )

    def test_backlog_work_ranks_after_dependency_work_and_shares_the_caps(self):
        c = snap(
            backlog_repo(issue(3), issue(4), prs=[pr(1), pr(2)]),
            cards=[
                asked(3),
                card(4, "Approved", [moved("Needs approval", "Approved", "owner")]),
            ],
        )
        result = plan(c, empty(), NOW)
        self.assertEqual(keys(result), ["o/r#1", "o/r#2", "o/r#4:build"])
        self.assertEqual(result["queued"], ["o/r#3:triage"])
        self.assertEqual(result["card_ops"], [mv(4, "In Progress")])

        L = empty()
        L["starts"] = [NOW.isoformat()] * 100
        result = plan(c, L, NOW)
        self.assertEqual((result["dispatch"], result["card_ops"]), ([], []))

    def test_a_failed_run_is_retried_once_then_parked_in_needs_info(self):
        L = empty()
        c = snap(backlog_repo(issue(5)), cards=[asked(5)])
        self.assertEqual(keys(plan(c, L, NOW)), ["o/r#5:triage"])
        finish(L, "o/r#5:triage", "failed", "crash", NOW)
        c = snap(backlog_repo(issue(5)), cards=[working(asked(5))])
        result = plan(c, L, NOW)
        self.assertEqual(
            [(t["key"], t["attempt"]) for t in result["dispatch"]],
            [("o/r#5:triage", 2)],
        )
        self.assertEqual(result["card_ops"], [])
        self.assertEqual(finish(L, "o/r#5:triage", "failed", "crash", NOW), "blocked")
        result = plan(c, L, NOW)
        self.assertEqual(result["dispatch"], [])
        self.assertEqual(result["card_ops"], [mv(5, "Needs info", add=["failed"])])

    def test_a_topup_triage_cannot_go_straight_to_a_fix(self):
        L = empty()
        c = snap(backlog_repo(issue(1), issue(2)), cards=[card(1), asked(2)])
        self.assertEqual(
            picked(plan(c, L, NOW)), [(2, "triage", "owner"), (1, "triage", "topup")]
        )
        for key in ["o/r#1:triage", "o/r#2:triage"]:
            finish(L, key, "fix-pending", "https://github.com/o/r/pull/9", NOW)
        c = snap(
            backlog_repo(issue(1), issue(2)),
            cards=[working(card(1)), working(asked(2))],
        )
        self.assertEqual(
            plan(c, L, NOW)["card_ops"], [mv(1, "Needs approval"), mv(2, "In Review")]
        )
        self.assertEqual(
            [L["tasks"][f"o/r#{n}:triage"]["status"] for n in (1, 2)],
            ["needs-approval", "fix-pending"],
        )

    def test_an_owner_reply_after_the_agents_last_comment_retriages(self):
        L = empty()
        plan(snap(backlog_repo(issue(1)), cards=[asked(1)]), L, NOW)
        finish(L, "o/r#1:triage", "needs-repro", "how do I reproduce?", NOW)
        result = plan(snap(backlog_repo(issue(1)), cards=[working(asked(1))]), L, NOW)
        self.assertEqual(result["card_ops"], [mv(1, "Needs info", add=["needs-repro"])])

        info = card(
            1,
            "Needs info",
            [moved("In Progress", "Needs info", "agent", "2026-10-21T10:00:00Z")],
            labels=["needs-repro"],
        )
        asked_first = [
            comment(OWNER, "2026-10-21T09:00:00Z"),
            comment(OWNER, "2026-10-21T10:00:00Z", by_agent=True),
        ]
        answered = asked_first + [comment(OWNER, "2026-10-21T11:00:00Z")]
        quiet = snap(backlog_repo(issue(1, comments=asked_first)), cards=[info])
        self.assertEqual(plan(quiet, L, NOW)["card_ops"], [])
        result = plan(
            snap(backlog_repo(issue(1, comments=answered)), cards=[info]), L, NOW
        )
        self.assertEqual(picked(result), [(1, "triage", "owner")])
        self.assertEqual(
            result["card_ops"],
            [mv(1, "Needs triage", remove=["needs-repro"]), mv(1, "In Progress")],
        )

    def test_only_cards_linked_to_an_issue_in_an_in_scope_repo_are_touched(self):
        unlinked = {**asked(3), "link": None}
        c = snap(
            backlog_repo(issue(1), issue(2), issue(4)),
            cards=[asked(1, repo="o/fork"), asked(2, type="pr"), unlinked, asked(4)],
        )
        result = plan(c, empty(), NOW)
        self.assertEqual(picked(result), [(4, "triage", "owner")])
        self.assertEqual(
            [op for op in result["card_ops"] if op["op"] != "create"],
            [mv(4, "In Progress")],
        )

    def test_a_review_card_closes_once_its_issue_is_closed(self):
        prs = [
            {
                "number": 9,
                "title": "Fix",
                "author": OWNER,
                "draft": False,
                "created_at": "2026-10-20T00:00:00Z",
                "linked_issues": [2],
            }
        ]
        c = snap(
            backlog_repo(issue(3), other_prs=prs),
            cards=[card(n, "In Review") for n in (1, 2, 3)],
        )
        self.assertEqual(
            plan(c, empty(), NOW)["card_ops"],
            [{"op": "close", "card": "card-1", "to": "Done"}],
        )

    def test_a_card_in_any_open_status_closes_once_its_issue_is_closed(self):
        open_statuses = (
            "Backlog",
            "Needs triage",
            "Needs approval",
            "Approved",
            "In Progress",
            "Needs info",
        )
        cards = [card(n, status) for n, status in enumerate(open_statuses, 1)]
        cards += [card(8, "Done"), card(9, "Canceled")]
        self.assertEqual(
            plan(snap(backlog_repo(), cards=cards), empty(), NOW)["card_ops"],
            [
                {"op": "close", "card": f"card-{n}", "to": "Done"}
                for n in range(1, len(open_statuses) + 1)
            ],
        )

    def test_a_card_stays_open_while_its_issue_may_still_be_open_or_worked_on(self):
        running = empty()
        start(running, "o/r#1:build", "t", NOW)
        full = backlog_repo(*(issue(n) for n in range(100, 200)))
        more_prs = {**backlog_repo(), "prs_cut": True}
        newer = (NOW + timedelta(minutes=1)).isoformat()
        for name, ledger, listed, c in [
            ("a run is going", running, backlog_repo(), card(1, "In Progress")),
            ("the issue list is cut", empty(), full, card(1, "Needs info")),
            ("the PR list is cut", empty(), more_prs, card(1, "Needs info")),
            (
                "the card is newer than the issue list",
                empty(),
                backlog_repo(),
                {**card(1), "created_at": newer},
            ),
        ]:
            with self.subTest(name):
                result = plan(snap(listed, cards=[c]), ledger, NOW)
                self.assertEqual(
                    [op for op in result["card_ops"] if op["op"] == "close"], []
                )

    def test_an_outcome_move_is_repeated_until_the_card_leaves_in_progress(self):
        L = empty()
        plan(snap(backlog_repo(issue(5)), cards=[asked(5)]), L, NOW)
        finish(L, "o/r#5:triage", "needs-approval", "plan posted", NOW)
        c = snap(backlog_repo(issue(5)), cards=[working(asked(5))])
        for _ in range(2):
            self.assertEqual(plan(c, L, NOW)["card_ops"], [mv(5, "Needs approval")])
        c = snap(backlog_repo(issue(5)), cards=[card(5, "Needs approval")])
        self.assertEqual(plan(c, L, NOW)["card_ops"], [])
        self.assertNotIn("o/r#5:triage", L["tasks"])

    def test_a_closed_duplicate_card_does_not_hide_the_issues_live_card(self):
        dup = {**card(5, "Duplicate"), "id": "dup-5"}
        for status, expected in [
            ("needs-approval", ([], [mv(5, "Needs approval")])),
            ("failed", ([("o/r#5:triage", 2)], [])),
        ]:
            with self.subTest(status):
                L = empty()
                plan(snap(backlog_repo(issue(5)), cards=[asked(5)]), L, NOW)
                finish(L, "o/r#5:triage", status, "x", NOW)
                c = snap(backlog_repo(issue(5)), cards=[dup, working(asked(5))])
                result = plan(c, L, NOW)
                self.assertEqual(
                    (
                        [(t["key"], t["attempt"]) for t in result["dispatch"]],
                        result["card_ops"],
                    ),
                    expected,
                )

    def test_backlog_cards_get_their_kind_and_repo_labels(self):
        bare = {**asked(5), "labels": []}
        half = {**card(6, "Needs approval"), "labels": ["kind: backlog"]}
        done = {**card(7, "Done"), "labels": []}
        c = snap(backlog_repo(issue(5), issue(6), issue(7)), cards=[bare, half, done])
        self.assertEqual(
            plan(c, empty(), NOW)["card_ops"],
            [
                mv(5, "Needs triage", add=["kind: backlog", "repo: r"]),
                mv(6, "Needs approval", add=["repo: r"]),
                mv(5, "In Progress"),
            ],
        )

    def test_a_multi_repo_build_stays_in_review_until_every_pr_merged(self):
        def snapshot(*y_prs):
            return snap(
                backlog_repo(name="o/x"),
                backlog_repo(name="o/y", other_prs=y_prs),
                cards=[card(5, "In Review", repo="o/x")],
            )

        self.assertEqual(
            plan(snapshot(other_pr(9, linked_refs=["o/x#5"])), empty(), NOW)[
                "card_ops"
            ],
            [],
        )
        self.assertEqual(
            plan(snapshot(), empty(), NOW)["card_ops"],
            [{"op": "close", "card": "card-5", "to": "Done"}],
        )


def active(name="o/r", head="h1", head_at="2026-10-20T00:00:00Z", issues=(), **kw):
    return {
        **backlog_repo(*issues, name=name),
        "head": head,
        "head_at": head_at,
        **kw,
    }


def found(number):
    return {**issue(number), "by_agent": True}


def last_scan(at, head="h0"):
    return {"at": at, "until": at, "head": head}


def taken(c, when):
    return {**c, "generated": when.isoformat()}


def parked(
    status,
    created_at="2026-10-21T12:30:00Z",
    title="o/r:scan — note",
    kind="kind: dependency",
):
    return {
        **owner_card("c1", title, status, [kind, "repo: r"]),
        "created_at": created_at,
    }


def scanned(key, status, at=NOW, head="h1", took=timedelta(0)):
    L = empty()
    start(L, key, "t", at)
    L["tasks"][key]["head"] = head
    finish(L, key, status, "note", at + took)
    return L


class ScanPlanTest(unittest.TestCase):
    def test_an_active_repo_never_scanned_gets_a_scan(self):
        L = empty()
        result = plan(cands(active()), L, NOW)
        self.assertEqual(
            result["dispatch"],
            [
                {
                    "repo": "o/r",
                    "key": "o/r:scan",
                    "kind": "scan",
                    "head": "h1",
                    "limit": 3,
                    "profile": True,
                    "attempt": 1,
                }
            ],
        )
        self.assertEqual(L["tasks"]["o/r:scan"]["head"], "h1")

    def test_a_repo_is_scanned_when_its_default_branch_moved_and_a_week_passed(self):
        old, recent = "2026-10-13T00:00:00+00:00", "2026-10-15T00:00:00+00:00"
        cases = {
            "no default branch": (repo(), None, []),
            "quiet for a month": (
                active(head_at="2026-09-21T11:00:00Z"),
                None,
                ["o/r:scan"],
            ),
            "fork": (active(fork=True), None, []),
            "head not moved": (active(), last_scan(old, head="h1"), []),
            "scanned this week": (active(), last_scan(recent), []),
            "due again": (active(), last_scan(old), ["o/r:scan"]),
        }
        for name, (r, last, expected) in cases.items():
            with self.subTest(name):
                L = empty()
                if last:
                    L["scans"] = {"o/r": last}
                self.assertEqual(keys(plan(cands(r), L, NOW)), expected)

    def test_scans_rank_last_and_run_one_at_a_time(self):
        c = cands(active("b/y"), active("a/x"), repo(prs=[pr(1)]))
        L = empty()
        self.assertEqual(keys(plan(c, L, NOW)), ["o/r#1", "a/x:scan"])
        self.assertEqual(keys(plan(c, L, NOW)), [])
        self.assertEqual(
            keys(plan(c, empty(), NOW, busy=frozenset({"a/x:scan"}))), ["o/r#1"]
        )

    def test_a_dormant_repo_gets_its_first_scan_before_any_repo_gets_a_second(self):
        dormant = active("a/x", head_at="2026-09-21T11:00:00Z")
        month_to_the_hour = active("a/x", head_at="2026-09-21T12:00:00Z")
        L = empty()
        L["scans"] = {"b/y": last_scan("2026-10-13T00:00:00+00:00")}
        self.assertEqual(
            keys(plan(cands(dormant, active("b/y")), L, NOW)), ["a/x:scan"]
        )
        for first, expected in ((dormant, "b/y:scan"), (month_to_the_hour, "a/x:scan")):
            c = cands(first, active("b/y"))
            self.assertEqual(keys(plan(c, empty(), NOW)), [expected])
        failed = scanned("a/x:scan", "failed")
        self.assertEqual(
            keys(plan(cands(dormant, active("b/y")), failed, NOW)), ["a/x:scan"]
        )
        failed = scanned("a/x:scan", "failed")
        failed["scans"] = {"a/x": last_scan("2026-10-13T00:00:00+00:00")}
        self.assertEqual(
            keys(plan(cands(dormant, active("b/y")), failed, NOW)), ["a/x:scan"]
        )

    def test_a_dormant_repo_waits_no_longer_than_others_for_its_next_scan(self):
        L = empty()
        L["scans"] = {
            "a/x": last_scan("2026-10-13T00:00:00+00:00"),
            "b/y": last_scan("2026-08-01T00:00:00+00:00"),
        }
        c = cands(active("a/x"), active("b/y", head_at="2026-09-20T12:00:00Z"))
        self.assertEqual(keys(plan(c, L, NOW)), ["b/y:scan"])

    def test_the_repo_scanned_longest_ago_goes_first(self):
        c = cands(active("a/x"), active("b/y"), active("c/z"))
        L = empty()
        L["scans"] = {
            "a/x": last_scan("2026-10-10T00:00:00+00:00"),
            "b/y": last_scan("2026-10-01T00:00:00+00:00"),
        }
        self.assertEqual(keys(plan(c, L, NOW)), ["c/z:scan"])
        L["scans"]["c/z"] = last_scan(NOW.isoformat())
        L["tasks"].clear()
        self.assertEqual(keys(plan(c, L, NOW)), ["b/y:scan"])

    def test_scans_stop_while_three_findings_wait_for_the_owner(self):
        waiting = snap(
            active(issues=[found(1), issue(2)]),
            active("a/x", issues=[found(3), found(4)]),
            cards=[
                card(1, "In Review"),
                card(3, "In Review", repo="a/x"),
                card(3, "Canceled", repo="a/x", type="pr"),
                card(4, "Canceled", repo="a/x"),
            ],
        )
        result = plan(waiting, empty(), NOW)
        self.assertEqual(
            [(t["key"], t["limit"]) for t in result["dispatch"]], [("a/x:scan", 1)]
        )

        full = cands(active(issues=[found(1), found(2), found(3)]), active("a/x"))
        self.assertEqual(keys(plan(full, empty(), NOW)), [])

        recarded = snap(
            active(issues=[found(1), found(2), found(3)]),
            active("a/x"),
            cards=[card(1, "Canceled"), {**card(1, "In Review"), "id": "card-9"}],
        )
        self.assertEqual(keys(plan(recarded, empty(), NOW)), [])

    def test_a_finished_scan_is_remembered_and_leaves_the_ledger(self):
        L = scanned("o/r:scan", "done")
        result = plan(cands(active()), L, NOW + timedelta(hours=49))
        at = NOW.isoformat()
        self.assertEqual(L["scans"], {"o/r": {"at": at, "until": at, "head": "h1"}})
        self.assertEqual(L["tasks"], {})
        self.assertEqual(
            (result["dispatch"], result["resolved"], result["newly_blocked"]),
            ([], [], []),
        )

    def test_a_commit_that_landed_while_the_scan_ran_is_scanned_next_time(self):
        L = scanned("o/r:scan", "done", took=timedelta(hours=3))
        later = NOW + timedelta(days=6)
        moved_on = taken(
            cands(active(head="h2", head_at="2026-10-21T12:30:00Z")), later
        )
        self.assertEqual(keys(plan(moved_on, L, later)), [])
        self.assertEqual(keys(plan(moved_on, L, NOW + timedelta(days=7))), ["o/r:scan"])

    def test_a_blocked_scan_stays_on_the_board_until_the_owner_closes_its_card(self):
        L = scanned("o/r:scan", "blocked")
        result = plan(snap(active(), active("a/x")), L, NOW)
        self.assertEqual(
            ops_of(result, "create"),
            [
                {
                    "op": "create",
                    "link": None,
                    "title": "o/r:scan — note",
                    "status": "Needs info",
                    "labels": ["kind: dependency", "repo: r"],
                }
            ],
        )
        self.assertEqual(keys(result), ["a/x:scan"])

        cases = {
            "open card": (parked("Needs info"), "h2", True, []),
            "card from an earlier time": (
                parked("Canceled", created_at="2026-10-01T00:00:00Z"),
                "h1",
                True,
                ["create"],
            ),
            "another task's closed card": (
                parked("Canceled", title="o/r:add-ci — note"),
                "h1",
                True,
                ["create"],
            ),
            "a closed card of another kind": (
                parked("Canceled", kind="kind: pr"),
                "h1",
                True,
                ["create"],
            ),
            "closed card": (parked("Canceled"), "h1", False, []),
        }
        for name, (c, head, kept, ops) in cases.items():
            with self.subTest(name):
                L = scanned("o/r:scan", "blocked")
                result = plan(snap(active(head=head), cards=[c]), L, NOW)
                self.assertEqual("o/r:scan" in L["tasks"], kept)
                self.assertEqual("o/r" in L["scans"], not kept)
                self.assertEqual([op["op"] for op in result["card_ops"]], ops)
                self.assertEqual(keys(result), [])

    def test_a_profile_pull_request_gets_its_own_card_beside_a_blocked_scan(self):
        L = scanned("o/r:scan", "blocked")
        L["tasks"]["o/r:scan"]["note"] = "held back; https://github.com/o/n/pull/9"
        profile = other_pr(9, labels=["needs-review"])
        c = snap(active(), backlog_repo(name="o/n", other_prs=[profile]))
        self.assertEqual(
            sorted(
                (op["status"], op["labels"][0])
                for op in ops_of(plan(c, L, NOW), "create")
            ),
            [("In Review", "kind: pr"), ("Needs info", "kind: dependency")],
        )

    def test_no_profile_pull_request_while_the_review_cap_is_full(self):
        full = plan(cands(active(), needs_review_open=5), empty(), NOW)
        self.assertEqual(
            [(t["key"], t["profile"]) for t in full["dispatch"]], [("o/r:scan", False)]
        )

    def test_a_run_that_could_not_read_the_board_leaves_a_blocked_scan_alone(self):
        for status in ("blocked", "failed"):
            with self.subTest(status):
                L = scanned("o/r:scan", "failed")
                plan(cands(active()), L, NOW)
                finish(L, "o/r:scan", status, "note", NOW)
                plan({**cands(active()), "owner": OWNER}, L, NOW)
                entry = L["tasks"]["o/r:scan"]
                self.assertEqual((entry["status"], entry["attempts"]), ("blocked", 2))
                self.assertEqual(L["scans"], {})

    def test_a_scan_that_failed_twice_is_tried_again_once_the_owner_closes_its_card(
        self,
    ):
        L = scanned("o/r:scan", "failed")
        c = snap(active())
        result = plan(c, L, NOW)
        self.assertEqual(
            [(t["key"], t["attempt"]) for t in result["dispatch"]], [("o/r:scan", 2)]
        )
        self.assertEqual(finish(L, "o/r:scan", "failed", "again", NOW), "blocked")
        self.assertEqual(keys(plan(c, L, NOW)), [])
        self.assertEqual(L["tasks"]["o/r:scan"]["status"], "blocked")

        closed = snap(active(head="h2"), cards=[parked("Canceled")])
        result = plan(closed, L, NOW)
        self.assertEqual(
            [(t["key"], t["attempt"]) for t in result["dispatch"]], [("o/r:scan", 1)]
        )
        self.assertEqual(L["scans"], {})

    def test_a_repo_that_left_scope_is_forgotten(self):
        L = scanned("gone/r:scan", "failed")
        L["scans"] = {"gone/r": last_scan(NOW.isoformat())}
        L["found"] = ["gone/r#1", "o/r#9"]
        plan(cands(repo()), L, NOW)
        self.assertEqual((L["tasks"], L["scans"], L["found"]), ({}, {}, []))

    def test_an_alert_for_a_package_named_scan_is_not_a_scan(self):
        L = scanned("o/r:dep:pip:scan", "done")
        plan(cands(repo(alerts=[alert(package="scan")])), L, NOW)
        self.assertEqual(L["tasks"]["o/r:dep:pip:scan"]["status"], "done")
        self.assertEqual(L["scans"], {})

    def test_a_scan_never_pushes_a_repo_past_the_issues_collect_reads(self):
        crowded = active(issues=[issue(n) for n in range(98)])
        self.assertEqual(keys(plan(cands(crowded), empty(), NOW)), [])
        roomy = active(issues=[issue(n) for n in range(97)])
        self.assertEqual(keys(plan(cands(roomy), empty(), NOW)), ["o/r:scan"])

    def test_no_scan_starts_from_a_snapshot_older_than_the_last_scan(self):
        L = scanned("o/r:scan", "done", at=NOW + timedelta(minutes=5))
        stale, later = cands(active(), active("a/x")), NOW + timedelta(minutes=10)
        for _ in range(2):
            self.assertEqual(keys(plan(stale, L, later)), [])
            self.assertEqual((list(L["tasks"]), L["scans"]), (["o/r:scan"], {}))
        self.assertEqual(keys(plan(taken(stale, later), L, later)), ["a/x:scan"])
        self.assertEqual(list(L["scans"]), ["o/r"])

        L = empty()
        L["scans"] = {"o/r": last_scan(later.isoformat(), "h1")}
        L["found"] = ["o/r#7"]
        self.assertEqual(keys(plan(stale, L, later)), [])
        self.assertEqual(L["found"], ["o/r#7"])

        L = scanned(
            "o/r:scan",
            "done",
            at=NOW - timedelta(minutes=10),
            took=timedelta(minutes=20),
        )
        plan(taken(cands(active()), later), L, later)
        L["found"] = ["o/r#7"]
        plan(cands(active()), L, later)
        self.assertEqual(L["found"], ["o/r#7"])

    def test_an_owner_issue_filed_while_a_scan_ran_counts_as_a_finding(self):
        ten = datetime(2026, 10, 21, 10, tzinfo=UTC)
        during = issue(1, created_at="2026-10-21T11:00:00Z")
        before = issue(1, created_at="2026-10-21T09:00:00Z")

        def running():
            L = empty()
            start(L, "o/r:scan", "t", ten)
            L["tasks"]["o/r:scan"]["head"] = "h1"
            return L

        def planned(first, ledger, name="o/r"):
            c = snap(
                active(),
                active(name, issues=[first, issue(2)]),
                cards=[card(1, repo=name), card(2, "Needs approval", repo=name)],
            )
            return picked(plan(c, ledger, NOW))

        L = running()
        self.assertEqual(planned(during, L), [])
        self.assertEqual(L["found"], ["o/r#1"])
        finish(L, "o/r:scan", "done", "x", NOW)
        self.assertEqual(planned(during, L), [])
        self.assertEqual(planned(during, L), [])

        self.assertEqual(planned(before, running()), [(1, "triage", "owner")])
        over = running()
        finish(over, "o/r:scan", "done", "x", ten + timedelta(minutes=30))
        self.assertEqual(planned(during, over), [(1, "triage", "owner")])
        self.assertEqual(planned(during, running(), "a/x"), [(1, "triage", "owner")])

    def test_an_issue_from_a_failed_attempt_is_still_a_finding_after_the_retry(self):
        L = scanned(
            "o/r:scan",
            "failed",
            at=datetime(2026, 10, 21, 9, tzinfo=UTC),
            took=timedelta(hours=1),
        )
        c = snap(
            active(issues=[issue(1, created_at="2026-10-21T09:30:00Z"), issue(2)]),
            cards=[card(1), card(2, "Needs approval")],
        )
        self.assertEqual(
            [(t["key"], t["limit"]) for t in plan(c, L, NOW)["dispatch"]],
            [("o/r:scan", 2)],
        )
        self.assertEqual(keys(plan(c, L, NOW + timedelta(minutes=30))), [])

    def test_only_the_owners_issues_from_a_scan_count_toward_the_limit(self):
        def limits(author):
            L = scanned("o/r:scan", "done", at=NOW - timedelta(hours=2))
            filed = issue(1, author=author, created_at="2026-10-21T10:00:00Z")
            c = snap(active(issues=[filed]), active("a/x"))
            result = plan(c, L, NOW)
            return L["found"], [(t["key"], t["limit"]) for t in result["dispatch"]]

        self.assertEqual(limits(OWNER), (["o/r#1"], [("a/x:scan", 2)]))
        self.assertEqual(limits("eve"), ([], [("a/x:scan", 3)]))

    def test_only_the_owners_issue_starting_with_the_marker_is_the_agents(self):
        def by_agent(body, author=OWNER):
            node = {
                "number": 1,
                "title": "t",
                "body": body,
                "createdAt": "2026-10-01T00:00:00Z",
                "author": {"login": author},
                "labels": {"nodes": []},
                "comments": {"nodes": []},
            }
            return backlog.issue_record(node, OWNER)["by_agent"]

        self.assertTrue(by_agent("<!-- backlog-agent -->\nx"))
        self.assertTrue(by_agent("\n <!-- backlog-agent -->\nx"))
        self.assertFalse(by_agent("see <!-- backlog-agent -->"))
        self.assertFalse(by_agent("<!-- backlog-agent -->\nx", author="mallory"))
        self.assertTrue(by_agent("no marker", author=backlog.AGENT))

    def test_the_agents_issue_and_comment_keep_the_owners_place(self):
        node = {
            "number": 1,
            "title": "t",
            "body": "x",
            "createdAt": "2026-10-01T00:00:00Z",
            "author": {"login": backlog.AGENT},
            "labels": {"nodes": []},
            "comments": {
                "nodes": [
                    {
                        "author": {"login": backlog.AGENT},
                        "createdAt": "2026-10-02T00:00:00Z",
                        "body": "y",
                    }
                ]
            },
        }
        record = backlog.issue_record(node, OWNER)
        self.assertEqual((record["author"], record["by_agent"]), (OWNER, True))
        self.assertEqual(
            {k: record["comments"][0][k] for k in ("author", "by_agent")},
            {"author": OWNER, "by_agent": True},
        )

    def test_sweep_keeps_the_clone_of_a_task_on_a_repo_with_a_dot_in_its_name(self):
        with tempfile.TemporaryDirectory() as d:
            work, key = Path(d), "o/o.github.io:scan"
            entry = {"thread_id": "", "task_id": "", "started": NOW.isoformat()}
            backlog.write_lock(work, key, entry)
            clone = work / "o-o.github.io-scan"
            clone.mkdir()
            busy, _ = backlog.sweep_locks(work, NOW)
            self.assertEqual((busy, clone.is_dir()), ({key}, True))


def other_pr(number, draft=False, linked_issues=(), linked_refs=(), labels=()):
    return {
        "number": number,
        "title": f"PR {number}",
        "author": OWNER,
        "draft": draft,
        "created_at": "2026-10-01T00:00:00Z",
        "labels": list(labels),
        "linked_issues": list(linked_issues),
        "linked_refs": list(linked_refs),
    }


def owner_card(id, title, status, labels, link=None):
    return {
        **card(0, status),
        "labels": list(labels),
        "id": id,
        "title": title,
        "link": link,
    }


def close(id):
    return {"op": "close", "card": id, "to": "Done"}


def twin(number, status="Backlog", attachments=(), created_at="2026-10-01T00:00:00Z"):
    return {
        **card(number, status),
        "id": f"card-{number}b",
        "identifier": f"JGA-{number}00",
        "created_at": created_at,
        "attachments": list(attachments),
    }


def ops_of(result, kind):
    return [op for op in result["card_ops"] if op["op"] == kind]


class CardGuardrailTest(unittest.TestCase):
    def test_a_second_open_card_for_an_issue_is_dropped_as_a_duplicate(self):
        c = snap(backlog_repo(issue(5)), cards=[card(5), twin(5, attachments=["x"])])
        result = plan(c, empty(), NOW)
        self.assertEqual(
            ops_of(result, "drop"),
            [
                {
                    "op": "drop",
                    "card": "card-5b",
                    "attachments": ["x"],
                    "to": "Duplicate",
                }
            ],
        )
        self.assertNotIn("card-5b", {op["card"] for op in ops_of(result, "move")})

    def test_the_card_the_owner_moved_on_is_kept(self):
        c = snap(backlog_repo(issue(5)), cards=[card(5), twin(5, "Needs info")])
        self.assertEqual(
            [op["card"] for op in ops_of(plan(c, empty(), NOW), "drop")], ["card-5"]
        )

    def test_closed_cards_are_never_dropped(self):
        c = snap(
            backlog_repo(issue(5)), cards=[card(5, "Done"), twin(5, attachments=["x"])]
        )
        self.assertEqual(ops_of(plan(c, empty(), NOW), "drop"), [])

    def test_an_open_issue_whose_cards_are_all_duplicates_gets_a_new_card(self):
        c = snap(backlog_repo(issue(5)), cards=[card(5, "Duplicate")])
        self.assertEqual(
            [op["link"]["number"] for op in ops_of(plan(c, empty(), NOW), "create")],
            [5],
        )

    def test_a_card_that_lost_its_github_link_is_linked_again(self):
        c = snap(backlog_repo(issue(5)), cards=[{**card(5), "attachments": []}])
        self.assertEqual(
            ops_of(plan(c, empty(), NOW), "link"),
            [
                {
                    "op": "link",
                    "card": "card-5",
                    "link": {"repo": "o/r", "number": 5, "type": "issue"},
                }
            ],
        )


class OwnerCardsPlanTest(unittest.TestCase):
    def test_every_open_issue_gets_a_card_once_the_sync_had_its_chance(self):
        c = snap(
            backlog_repo(
                issue(1, author="eve"),
                issue(2),
                issue(3, created_at="2026-10-21T11:30:00Z"),
            ),
            cards=[card(2, "Done")],
        )
        self.assertEqual(
            [op for op in plan(c, empty(), NOW)["card_ops"] if op["op"] == "create"],
            [
                {
                    "op": "create",
                    "link": {"repo": "o/r", "number": 1, "type": "issue"},
                    "title": "Issue 1",
                    "status": "Backlog",
                    "labels": ["kind: backlog", "repo: r"],
                }
            ],
        )

    def test_only_a_mention_of_an_issue_keeps_a_pull_request_off_the_board(self):
        def carded(ref, cards=()):
            c = snap(
                backlog_repo(issue(5), name="o/x"),
                backlog_repo(name="o/y", other_prs=[other_pr(9, linked_refs=[ref])]),
                cards=[card(5, "Needs approval", repo="o/x"), *cards],
            )
            return [
                (op["link"]["repo"], op["link"]["number"])
                for op in plan(c, empty(), NOW)["card_ops"]
                if op["op"] == "create"
            ]

        self.assertEqual(carded("o/x#5"), [])
        self.assertEqual(carded("o/x#6", [card(6, "Done", repo="o/x")]), [])
        self.assertEqual(carded("o/x#7"), [("o/y", 9)])

    def test_pull_request_cards_open_and_close(self):
        def pr_card(n, status="In Review", repo="o/r"):
            link = {"repo": repo, "number": n, "type": "pr"}
            return owner_card(f"pr-{n}", f"PR {n}", status, ["kind: pr"], link)

        c = snap(
            backlog_repo(
                issue(9),
                other_prs=[
                    other_pr(1),
                    other_pr(2, draft=True),
                    other_pr(3, linked_issues=[9]),
                    other_pr(4),
                ],
            ),
            cards=[
                card(9, "Needs approval"),
                pr_card(4),
                pr_card(5),
                pr_card(6, "Done"),
                pr_card(7, repo="o/fork"),
            ],
        )
        self.assertEqual(
            plan(c, empty(), NOW)["card_ops"],
            [
                {
                    "op": "create",
                    "link": {"repo": "o/r", "number": 1, "type": "pr"},
                    "title": "PR 1",
                    "status": "In Review",
                    "labels": ["kind: pr", "repo: r"],
                },
                {
                    "op": "create",
                    "link": {"repo": "o/r", "number": 2, "type": "pr"},
                    "title": "PR 2",
                    "status": "In Review",
                    "labels": ["kind: pr", "repo: r", "draft"],
                },
                close("pr-5"),
            ],
        )

    def test_dependency_work_that_needs_the_owner_gets_a_card_until_resolved(self):
        L = empty()
        for key, status, note in [
            ("o/r:dep:pip:urllib3", "blocked", "no patched version\nmore"),
            ("o/r#1", "done", "review lane"),
            ("o/r#2", "done", "auto-merge lane"),
            ("o/r#3", "blocked", "conflicts"),
            ("o/r:fix-main", "blocked", "flaky"),
        ]:
            start(L, key, "t", NOW)
            finish(L, key, status, note, NOW)
        dependency = ["kind: dependency", "repo: r"]
        c = snap(
            backlog_repo(
                prs=[
                    pr(1, labels=["needs-review"]),
                    pr(2, checks="green"),
                    pr(3, labels=["agent:blocked"]),
                ],
                other_prs=[],
            ),
            cards=[
                owner_card("d-3", "o/r#3 — conflicts", "In Review", dependency),
                owner_card("d-4", "o/r#4 — gone", "Needs info", dependency),
                owner_card("d-5", "o/r:fix-main — flaky", "Needs info", dependency),
                owner_card("d-6", "o/r#6 — done", "Done", dependency),
            ],
        )
        c["repos"][0]["alerts"] = [alert()]
        c["repos"][0]["main"] = "red"
        self.assertEqual(
            plan(c, L, NOW)["card_ops"],
            [
                close("d-4"),
                {
                    "op": "create",
                    "link": None,
                    "title": "o/r:dep:pip:urllib3 — no patched version",
                    "status": "Needs info",
                    "labels": dependency,
                },
                {
                    "op": "create",
                    "link": {"repo": "o/r", "number": 1, "type": "pr"},
                    "title": "o/r#1 — review lane",
                    "status": "In Review",
                    "labels": dependency,
                },
                mv(3, "Needs info") | {"card": "d-3"},
            ],
        )

    def test_a_dependency_pr_in_the_review_lane_gets_a_dependency_card(self):
        L = empty()
        start(L, "o/r:dep:pip:urllib3", "t", NOW)
        finish(L, "o/r:dep:pip:urllib3", "done", "https://github.com/o/r/pull/7", NOW)
        c = snap(
            backlog_repo(other_prs=[other_pr(7, labels=["needs-review"])]),
        )
        c["repos"][0]["alerts"] = [alert()]
        self.assertEqual(
            plan(c, L, NOW)["card_ops"],
            [
                {
                    "op": "create",
                    "link": None,
                    "title": "o/r:dep:pip:urllib3 — https://github.com/o/r/pull/7",
                    "status": "In Review",
                    "labels": ["kind: dependency", "repo: r"],
                }
            ],
        )

    def test_an_alert_on_a_package_named_like_a_backlog_kind_is_dependency_work(self):
        L = empty()
        start(L, "o/r:dep:pip:build", "t", NOW)
        c = snap(backlog_repo(issue(1)), cards=[card(1)])
        c["repos"][0]["alerts"] = [alert("build")]
        self.assertEqual(picked(plan(c, L, NOW)), [(1, "triage", "topup")])
        L = empty()
        start(L, "o/r:dep:pip:build", "t", NOW)
        finish(L, "o/r:dep:pip:build", "blocked", "no patched version", NOW)
        c = snap(backlog_repo())
        c["repos"][0]["alerts"] = [alert("build")]
        self.assertEqual(
            plan(c, L, NOW)["card_ops"],
            [
                {
                    "op": "create",
                    "link": None,
                    "title": "o/r:dep:pip:build — no patched version",
                    "status": "Needs info",
                    "labels": ["kind: dependency", "repo: r"],
                }
            ],
        )

    def test_without_a_board_no_cards_are_made(self):
        L = empty()
        start(L, "o/r#1", "t", NOW)
        finish(L, "o/r#1", "blocked", "stuck", NOW)
        c = cands({**repo(prs=[pr(1)]), "other_prs": [other_pr(2)], "issues": []})
        self.assertEqual(plan(c, L, NOW)["card_ops"], [])


HEAD = "a" * 40
REVIEW = "o/r#12:review"
LATER = NOW + timedelta(hours=2)


def agent_pr(
    number=12, issues=(1,), head=HEAD, draft=False, labels=(), linked_refs=(), **review
):
    return {
        **other_pr(number, draft, issues, linked_refs, labels),
        "head": head,
        "base": "main",
        "state": "OPEN",
        "merge_state": "CLEAN",
        "review": {
            "checks": "green",
            "pushed_at": "2026-10-21T10:00:00Z",
            "files": ["a.py"],
            "changed_files": 1,
            "lines": 7,
            "unresolved": 0,
            "feedback_at": None,
            "owner_feedback_at": None,
            **review,
        },
    }


def reviewable(*prs, cards=None):
    prs = prs or (agent_pr(),)
    numbers = sorted({n for p in prs for n in p["linked_issues"]})
    return snap(
        backlog_repo(*map(issue, numbers), other_prs=prs),
        cards=[card(n, "In Review") for n in numbers] if cards is None else cards,
    )


def reviewed(
    status="no-land", note=f"not_trivial {HEAD}", runs=1, took=timedelta(minutes=20)
):
    L = empty()
    for _ in range(runs):
        start(L, REVIEW, "t", NOW)
        finish(L, REVIEW, status, note, NOW + took)
    return L


def rounds(result):
    return [(t["key"], t["round"]) for t in result["dispatch"]]


def without(record, field):
    return {k: v for k, v in record.items() if k != field}


class ReviewPlanTest(unittest.TestCase):
    def test_an_agent_pull_request_whose_card_is_in_review_gets_a_review_run(self):
        L = empty()
        result = plan(reviewable(), L, NOW)
        self.assertEqual(
            result["dispatch"],
            [
                {
                    "key": REVIEW,
                    "kind": "review",
                    "repo": "o/r",
                    "pr": 12,
                    "head": HEAD,
                    "round": 1,
                    "attempt": 1,
                }
            ],
        )
        self.assertEqual(result["card_ops"], [])
        self.assertEqual(L["tasks"][REVIEW]["status"], "running")

    def test_a_pull_request_the_agent_did_not_open_gets_no_review(self):
        c = reviewable(other_pr(12, linked_issues=[1]))
        self.assertEqual(keys(plan(c, empty(), NOW)), [])

    def test_a_reviewed_head_is_not_reviewed_again(self):
        for status, note in [
            ("no-land", f"not_trivial {HEAD}"),
            ("land", f"clean {HEAD}"),
        ]:
            with self.subTest(status):
                L = reviewed(status, note)
                self.assertEqual(keys(plan(reviewable(), L, LATER)), [])

    def test_a_failed_review_is_run_again(self):
        L = reviewed("failed", f"review_error {HEAD}")
        self.assertEqual(rounds(plan(reviewable(), L, LATER)), [(REVIEW, 2)])

    def test_a_new_head_is_reviewed(self):
        c = reviewable(agent_pr(head="b" * 40))
        self.assertEqual(rounds(plan(c, reviewed(), LATER)), [(REVIEW, 2)])

    def test_feedback_given_after_a_review_started_starts_another(self):
        for at, expected in [
            ("2026-10-21T11:00:00Z", []),
            ("2026-10-21T12:10:00Z", [(REVIEW, 2)]),
            ("2026-10-21T13:00:00Z", [(REVIEW, 2)]),
        ]:
            with self.subTest(at):
                c = reviewable(agent_pr(feedback_at=at))
                self.assertEqual(rounds(plan(c, reviewed(), LATER)), expected)

    def test_red_checks_on_a_push_made_after_a_review_started_start_another(self):
        for checks, pushed_at, expected in [
            ("red", "2026-10-21T13:00:00Z", [(REVIEW, 2)]),
            ("red", "2026-10-21T12:10:00Z", [(REVIEW, 2)]),
            ("red", "2026-10-21T11:00:00Z", []),
            ("green", "2026-10-21T13:00:00Z", []),
        ]:
            with self.subTest(checks=checks, pushed_at=pushed_at):
                c = reviewable(agent_pr(checks=checks, pushed_at=pushed_at))
                self.assertEqual(rounds(plan(c, reviewed(), LATER)), expected)

    def test_a_conflict_the_default_branch_made_after_a_review_starts_another(self):
        for state, main_at, runs, expected in [
            ("DIRTY", "2026-10-21T13:00:00Z", 1, [(REVIEW, 2)]),
            ("DIRTY", "2026-10-21T12:10:00Z", 1, [(REVIEW, 2)]),
            ("DIRTY", "2026-10-21T11:00:00Z", 1, []),
            ("DIRTY", None, 1, []),
            ("DIRTY", "2026-10-21T13:00:00Z", backlog.REVIEW_ROUNDS, []),
            ("BEHIND", "2026-10-21T13:00:00Z", 1, []),
            ("UNKNOWN", "2026-10-21T13:00:00Z", 1, []),
        ]:
            with self.subTest(state=state, main_at=main_at, runs=runs):
                c = reviewable({**agent_pr(), "merge_state": state})
                c["repos"][0]["head_at"] = main_at
                L = reviewed(runs=runs)
                self.assertEqual(rounds(plan(c, L, LATER)), expected)

    def test_a_conflict_does_not_wait_for_checks_github_never_starts(self):
        for state, expected in [("DIRTY", [REVIEW]), ("BLOCKED", [])]:
            with self.subTest(state):
                c = reviewable({**agent_pr(checks="pending"), "merge_state": state})
                self.assertEqual(keys(plan(c, empty(), NOW)), expected)

    def test_without_a_board_no_review_starts(self):
        c = without(reviewable(), "board")
        self.assertEqual(keys(plan(c, empty(), NOW)), [])

    def test_no_review_starts_until_every_linked_issue_has_a_card_in_review(self):
        both = agent_pr(issues=[1, 2])
        far = agent_pr(linked_refs=["o/x#5"])
        cases = {
            "no card": (agent_pr(), []),
            "in progress": (agent_pr(), [card(1, "In Progress")]),
            "done": (agent_pr(), [card(1, "Done")]),
            "a pull request card": (agent_pr(), [card(1, "In Review", type="pr")]),
            "one of two": (both, [card(1, "In Review"), card(2, "Needs approval")]),
            "an issue of another repo": (far, [card(1, "In Review")]),
        }
        for name, (p, cards) in cases.items():
            with self.subTest(name):
                c = reviewable(p, cards=cards)
                self.assertEqual(keys(plan(c, empty(), NOW)), [])
        c = reviewable(
            far, cards=[card(1, "In Review"), card(5, "In Review", repo="o/x")]
        )
        self.assertEqual(keys(plan(c, empty(), NOW)), [REVIEW])

    def test_a_pull_request_the_owner_holds_gets_no_review(self):
        for p, expected in [
            (agent_pr(draft=True), []),
            (agent_pr(labels=["agent:hold"]), []),
            (agent_pr(labels=["agent:blocked"]), []),
            (agent_pr(labels=["needs-review"]), [REVIEW]),
        ]:
            with self.subTest(draft=p["draft"], labels=p["labels"]):
                self.assertEqual(keys(plan(reviewable(p), empty(), NOW)), expected)

    def test_a_review_waits_while_the_checks_are_pending(self):
        for checks, expected in [
            ("pending", []),
            ("green", [REVIEW]),
            ("red", [REVIEW]),
            (None, [REVIEW]),
        ]:
            with self.subTest(checks):
                c = reviewable(agent_pr(checks=checks))
                self.assertEqual(keys(plan(c, empty(), NOW)), expected)

    def test_a_review_waits_half_an_hour_after_the_last_push_or_feedback(self):
        for p, expected in [
            (agent_pr(pushed_at="2026-10-21T11:45:00Z"), []),
            (agent_pr(pushed_at="2026-10-21T11:31:00Z"), []),
            (agent_pr(feedback_at="2026-10-21T11:45:00Z"), []),
            (
                agent_pr(
                    pushed_at="2026-10-21T11:45:00Z", feedback_at="2026-10-21T11:00:00Z"
                ),
                [],
            ),
            (
                agent_pr(
                    pushed_at="2026-10-21T11:30:00Z", feedback_at="2026-10-21T11:00:00Z"
                ),
                [REVIEW],
            ),
        ]:
            with self.subTest(p["review"]):
                self.assertEqual(keys(plan(reviewable(p), empty(), NOW)), expected)

    def test_a_review_waits_for_the_triage_and_build_runs_of_its_issue(self):
        for kind in ("triage", "build"):
            for status in ("running", "failed"):
                with self.subTest(kind=kind, status=status):
                    L = empty()
                    start(L, f"o/r#1:{kind}", "t", NOW)
                    if status == "failed":
                        finish(L, f"o/r#1:{kind}", "failed", "boom", NOW)
                    self.assertEqual(keys(plan(reviewable(), L, NOW)), [])

    def test_one_review_runs_at_a_time(self):
        c = reviewable(agent_pr(12), agent_pr(13, issues=[2]))
        L = empty()
        result = plan(c, L, NOW)
        self.assertEqual((keys(result), result["queued"]), ([REVIEW], []))
        self.assertEqual(keys(plan(c, L, NOW)), [])
        claimed = frozenset({REVIEW})
        self.assertEqual(keys(plan(c, empty(), NOW, busy=claimed)), [])

    def test_the_pull_request_that_waited_longest_is_reviewed_first(self):
        c = reviewable(
            agent_pr(
                12, pushed_at="2026-10-21T09:00:00Z", feedback_at="2026-10-21T11:00:00Z"
            ),
            agent_pr(13, issues=[2], pushed_at="2026-10-21T10:00:00Z"),
        )
        self.assertEqual(keys(plan(c, empty(), NOW)), ["o/r#13:review"])

    def test_a_pull_request_gets_three_review_runs(self):
        c = reviewable(agent_pr(head="b" * 40))
        self.assertEqual(rounds(plan(c, reviewed(runs=2), LATER)), [(REVIEW, 3)])
        self.assertEqual(keys(plan(c, reviewed(runs=3), LATER)), [])
        failed = reviewed("failed", f"review_error {HEAD}", runs=3)
        self.assertEqual(keys(plan(reviewable(), failed, LATER)), [])
        red = reviewable(agent_pr(checks="red", pushed_at="2026-10-21T13:00:00Z"))
        self.assertEqual(keys(plan(red, reviewed(runs=3), LATER)), [])

    def test_the_owners_feedback_after_the_last_review_ended_buys_another_run(self):
        during, after = "2026-10-21T12:10:00Z", "2026-10-21T12:30:00Z"
        cases = {
            "the owner, after it ended": (after, after, [(REVIEW, 4)]),
            "the owner, while it ran": (during, during, []),
            "a bot, after it ended": (after, during, []),
        }
        for name, (feedback_at, owner_feedback_at, expected) in cases.items():
            with self.subTest(name):
                p = agent_pr(
                    feedback_at=feedback_at, owner_feedback_at=owner_feedback_at
                )
                L = reviewed(runs=3, took=timedelta(minutes=20))
                self.assertEqual(rounds(plan(reviewable(p), L, LATER)), expected)

    def test_a_review_runs_after_dependency_work_and_before_builds_and_triage(self):
        approved = card(6, "Approved", [moved("Needs approval", "Approved", "owner")])
        c = snap(
            backlog_repo(
                issue(1), issue(5), issue(6), prs=[pr(7)], other_prs=[agent_pr()]
            ),
            cards=[card(1, "In Review"), asked(5), approved],
        )
        result = plan(c, empty(), NOW)
        self.assertEqual(keys(result), ["o/r#7", REVIEW, "o/r#6:build"])
        self.assertEqual(result["queued"], ["o/r#5:triage"])

    def test_a_review_counts_against_the_daily_cap(self):
        L = empty()
        plan(reviewable(), L, NOW)
        self.assertEqual(used_today(L, NOW), 1)
        L = empty()
        L["starts"] = [NOW.isoformat()] * backlog.DAILY_CAP
        result = plan(reviewable(), L, NOW)
        self.assertEqual((keys(result), result["queued"]), ([], [REVIEW]))

    def test_a_review_entry_lives_as_long_as_its_pull_request_is_open(self):
        L = reviewed("land", f"clean {HEAD}")
        plan(reviewable(), L, LATER)
        self.assertEqual(L["tasks"][REVIEW]["status"], "land")
        closed = snap(backlog_repo(issue(1)), cards=[card(1, "In Review")])
        result = plan(closed, L, LATER)
        self.assertEqual((L["tasks"], result["resolved"]), ({}, []))

    def test_a_review_entry_is_dropped_once_the_pull_request_is_no_agent_pull_request(
        self,
    ):
        L = reviewed()
        plan(reviewable(other_pr(12, linked_issues=[1])), L, LATER)
        self.assertEqual(L["tasks"], {})

    def test_a_pull_request_with_a_value_missing_gets_no_review(self):
        whole = agent_pr()
        cases = {
            "head": without(whole, "head"),
            "draft": without(whole, "draft"),
            "labels": without(whole, "labels"),
            "pushed_at": {**whole, "review": without(whole["review"], "pushed_at")},
            "checks": {**whole, "review": without(whole["review"], "checks")},
            "linked issue": agent_pr(issues=[]),
        }
        for name, p in cases.items():
            with self.subTest(name):
                self.assertEqual(keys(plan(reviewable(p), empty(), NOW)), [])

    def test_a_pull_request_not_onto_the_default_branch_gets_no_review(self):
        cases = {
            "another base": reviewable({**agent_pr(), "base": "release"}),
            "no base": reviewable(without(agent_pr(), "base")),
            "no default branch": reviewable(),
        }
        cases["no default branch"]["repos"][0]["default_branch"] = None
        for name, c in cases.items():
            with self.subTest(name):
                self.assertEqual(keys(plan(c, empty(), NOW)), [])

    def test_a_pull_request_closed_since_it_was_listed_gets_no_review(self):
        for state in ("CLOSED", "MERGED"):
            with self.subTest(state):
                c = reviewable({**agent_pr(), "state": state})
                self.assertEqual(keys(plan(c, empty(), NOW)), [])

    def test_a_land_verdict_is_kept_only_with_the_clean_reason_and_the_head(self):
        url = "https://github.com/o/r/pull/12"
        for status, note, stored, head in [
            ("land", f"clean {HEAD} {url}; converged", "land", HEAD),
            ("land", f"not_trivial {HEAD} {url}", "no-land", HEAD),
            ("land", f"clean; head {HEAD}", "no-land", HEAD),
            ("land", f"clean but see below {HEAD}", "no-land", HEAD),
            ("land", f"not clean {HEAD}", "no-land", HEAD),
            ("land", f"clean {HEAD}0", "no-land", None),
            ("land", "clean", "no-land", None),
            ("no-land", f"off_plan {HEAD} {url}; too wide", "no-land", HEAD),
        ]:
            with self.subTest(status=status, note=note):
                L = empty()
                start(L, REVIEW, "t", NOW)
                self.assertEqual(finish(L, REVIEW, status, note, NOW), stored)
                entry = L["tasks"][REVIEW]
                self.assertEqual((entry["status"], entry["head"]), (stored, head))

    def test_a_later_no_land_takes_back_a_land_already_recorded(self):
        L = reviewed("land", f"clean {HEAD}")
        self.assertEqual(
            finish(L, REVIEW, "no-land", f"not_trivial {HEAD}", NOW), "no-land"
        )
        self.assertEqual(L["tasks"][REVIEW]["status"], "no-land")
        with self.assertRaises(SystemExit):
            finish(L, REVIEW, "land", f"clean {HEAD}", NOW)

    def test_a_finished_build_does_not_stop_a_review(self):
        L = empty()
        start(L, "o/r#1:build", "t", NOW)
        finish(L, "o/r#1:build", "fix-pending", "x", NOW)
        self.assertEqual(keys(plan(reviewable(), L, NOW)), [REVIEW])

    def test_a_running_build_of_a_second_linked_issue_stops_a_review(self):
        L = empty()
        start(L, "o/r#2:build", "t", NOW)
        c = reviewable(agent_pr(issues=[1, 2]))
        self.assertNotIn(REVIEW, keys(plan(c, L, NOW)))

    def test_running_work_that_is_no_review_does_not_stop_a_review(self):
        c = snap(
            backlog_repo(issue(1), prs=[pr(7)], other_prs=[agent_pr()]),
            cards=[card(1, "In Review")],
        )
        L = empty()
        start(L, "o/r#7", "t", NOW)
        self.assertEqual(keys(plan(c, L, NOW)), [REVIEW])

    def test_a_review_that_keeps_failing_is_never_blocked(self):
        L = empty()
        for status in ("failed", "blocked", "done", "fix-pending"):
            start(L, REVIEW, "t", NOW)
            self.assertEqual(finish(L, REVIEW, status, "boom", NOW), "failed")
        self.assertEqual(L["tasks"][REVIEW]["status"], "failed")

    def test_a_review_that_is_not_running_takes_no_verdict(self):
        L = reviewed()
        for ledger in (L, empty()):
            with self.assertRaises(SystemExit):
                finish(ledger, REVIEW, "land", f"clean {HEAD}", NOW)
        self.assertEqual(L["tasks"][REVIEW]["status"], "no-land")

    def test_a_review_entry_never_gets_a_card(self):
        note = f"clean {HEAD} https://github.com/o/r/pull/12"
        c = reviewable(agent_pr(labels=["needs-review"]))
        for status in ("land", "no-land", "failed"):
            with self.subTest(status):
                self.assertEqual(plan(c, reviewed(status, note), NOW)["card_ops"], [])

    def test_a_review_entry_an_older_ledger_left_blocked_is_not_dependency_work(self):
        far = agent_pr(issues=[], linked_refs=["o/x#5"], labels=["needs-review"])
        L = reviewed("land", f"clean {HEAD} https://github.com/o/r/pull/12")
        L["tasks"][REVIEW]["status"] = "blocked"
        self.assertEqual(
            plan(reviewable(far), L, NOW)["card_ops"],
            [
                {
                    "op": "create",
                    "link": {"repo": "o/r", "number": 12, "type": "pr"},
                    "title": "PR 12",
                    "status": "In Review",
                    "labels": ["kind: pr", "repo: r"],
                }
            ],
        )


DUE = NOW + backlog.LAND_DELAY


PROTECTED_PATHS = """
.github/workflows/ci.yml a/b/.github/x.yml .gitlab-ci.yml .pre-commit-config.yaml
CODEOWNERS docs/CODEOWNERS
.claude/settings.json .agents/x.md .cursor/rules/a.mdc .cursorrules .mcp.json
CLAUDE.md sub/CLAUDE.local.md AGENTS.md GEMINI.md skills/x/SKILL.md
pyproject.toml sub/pyproject.toml setup.py setup.cfg requirements.txt
requirements-dev.txt tox.ini noxfile.py pytest.ini tests/conftest.py .coveragerc
codecov.yml codecov.yaml package.json tsconfig.json tsconfig.build.json
jest.config.js vitest.config.ts playwright.config.ts Cargo.toml go.mod go.sum
uv.lock Cargo.lock flake.lock package-lock.json pnpm-lock.yaml flake.nix
nix/shell.nix Makefile justfile Dockerfile Dockerfile.dev compose.yml
docker-compose.prod.yaml ruff.toml .ruff.toml mypy.ini biome.json biome.jsonc
eslint.config.mjs .eslintrc .eslintrc.json
scripts/run.py tools/scripts/run.py install.sh bin/x.sh .env .env.local
config/.envrc
.gitmodules Pipfile bun.lockb npm-shrinkwrap.json .npmrc .husky/pre-commit
.circleci/config.yml Taskfile.yml Taskfile.yaml requirements/dev.txt bin/deploy
makefile dockerfile claude.md .GitHub/workflows/ci.yml
"""
FREE_PATHS = """
src/app/main.py docs/guide.md tests/test_x.py README.md src/environment.py
src/lockfile.py docs/makefile-tips.md src/scripts.py composer.py src/github/api.py
src/nix.py shell.py tsconfig-docs/schema.json
tests/test_setup.py src/mypackage.json notscripts/a.py docs/requirements.md
src/bin.py cabin/a.py
"""


def cleared(*keys, head=HEAD):
    L, keys = empty(), keys or (REVIEW,)
    for n, key in enumerate(keys):
        at = NOW - timedelta(minutes=len(keys) - 1 - n)
        start(L, key, "t", at - timedelta(minutes=20))
        finish(L, key, "land", f"clean {head}", at)
    return L


def spread(*numbers):
    names = {n: "o/r" if i == 0 else f"o/r{n}" for i, n in enumerate(numbers)}
    repos = [
        {**backlog_repo(issue(1), name=name, other_prs=[agent_pr(n)]), "land": True}
        for n, name in names.items()
    ]
    cards = [card(1, "In Review", repo=name) for name in names.values()]
    return snap(*repos, cards=cards)


def landable(*prs, cards=None, **fields):
    c = reviewable(*prs, cards=cards)
    c["repos"][0].update({"land": True, **fields})
    return c


TRIAGED = [("Needs triage", "agent"), ("In Progress", "agent")]
AGENT_ONLY = trail(*TRIAGED, ("In Review", "agent"))
OWNER_ACTS = {
    "approved the plan": trail(
        *TRIAGED,
        ("Needs approval", "agent"),
        ("Approved", "owner"),
        ("In Progress", "agent"),
        ("In Review", "agent"),
    ),
    "asked for the triage": trail(
        ("Needs triage", "owner"), ("In Progress", "agent"), ("In Review", "agent")
    ),
    "moved the card into review": trail(*TRIAGED, ("In Review", "owner")),
    "asked for the triage, then replied to the agent's question": trail(
        ("Needs triage", "owner"),
        ("In Progress", "agent"),
        ("Needs info", "agent"),
        *TRIAGED,
        ("In Review", "agent"),
    ),
}
NO_OWNER_ACT = {
    "no history": [],
    "only the agent's moves": AGENT_ONLY,
    "another user's move into review": trail(*TRIAGED, ("In Review", "other")),
    "an old approval, then the agent's triage and another user's move": trail(
        ("Needs approval", "agent"),
        ("Approved", "owner"),
        ("In Progress", "agent"),
        ("Needs info", "agent"),
        *TRIAGED,
        ("In Review", "other"),
    ),
    "an old move into review, then another user's": trail(
        ("In Review", "owner"), ("In Progress", "agent"), ("In Review", "other")
    ),
    "asked for the triage, then another user approved": trail(
        ("Needs triage", "owner"),
        ("In Progress", "agent"),
        ("Needs approval", "agent"),
        ("Approved", "other"),
        ("In Review", "other"),
    ),
    "asked for the triage, then another user sent it back to triage": trail(
        ("Needs triage", "owner"),
        ("In Progress", "agent"),
        ("Needs info", "agent"),
        ("Needs triage", "other"),
        ("In Progress", "agent"),
        ("In Review", "agent"),
    ),
    "asked for the triage, pulled it back, then another user's move": trail(
        ("Needs triage", "owner"),
        ("In Progress", "agent"),
        ("In Review", "agent"),
        ("Backlog", "owner"),
        ("In Review", "other"),
    ),
    "approved the plan, pulled it back, then another user's move": trail(
        *TRIAGED,
        ("Needs approval", "agent"),
        ("Approved", "owner"),
        ("Backlog", "owner"),
        ("In Review", "other"),
    ),
    "asked for the triage, pulled it back, then only the agent's moves": trail(
        ("Needs triage", "owner"),
        ("In Progress", "agent"),
        ("Backlog", "owner"),
        ("In Progress", "agent"),
        ("In Review", "agent"),
    ),
    "an old approval, then a triage the top-up started": [
        moved("Needs approval", "Approved", "owner"),
        *AGENT_ONLY,
    ],
    "an old approval, then a triage start that names no status it left": [
        moved("Needs approval", "Approved", "owner"),
        moved(None, "Needs triage", "agent"),
        *AGENT_ONLY[1:],
    ],
    "canceled it, then the agent's move into review": trail(
        *TRIAGED, ("Canceled", "owner"), ("In Review", "agent")
    ),
    "moved it to needs approval, then the agent's move into review": trail(
        *TRIAGED, ("Needs approval", "owner"), ("In Review", "agent")
    ),
    "a move into review that the top-up's start overtook": [
        moved("Backlog", "In Review", "owner"),
        moved("In Review", "Needs triage", "agent"),
        *AGENT_ONLY[1:],
    ],
}


def finding(history=(), remembered=False, status="In Review"):
    c, L = landable(cards=[card(1, status, history)]), cleared()
    if remembered:
        L["found"] = ["o/r#1"]
    else:
        c["repos"][0]["issues"] = [found(1)]
    return c, L


def earned(n=5, **fields):
    return [
        {**landing(100 + i, f"s{i}", repo="o/elsewhere"), "finding": True, **fields}
        for i in range(n)
    ]


def elsewhere(**fields):
    return {**backlog_repo(name="o/elsewhere"), "land": True, **fields}


def lands(result):
    return [t["pr"] for t in result["lands"]]


def why(result):
    return [(g["pr"], g["why"]) for g in result["greenlit"]]


def scene(passing):
    def ok(rule):
        return rule <= passing

    p = agent_pr(
        head=HEAD if ok(2) else "b" * 40,
        draft=not ok(5),
        checks="green" if ok(10) else "red",
        unresolved=0 if ok(12) else 1,
        lines=7 if ok(13) else 301,
        files=["a.py"] if ok(14) else [".github/x.yml"],
    )
    p["state"] = "OPEN" if ok(3) else "CLOSED"
    p["base"] = "main" if ok(4) else "release"
    p["merge_state"] = "CLEAN" if ok(9) else "BLOCKED"
    r = {
        **backlog_repo(
            issue(1, author=OWNER if ok(6) else "eve"),
            other_prs=[p] if ok(8) else [p, agent_pr(13)],
        ),
        "main": "green" if ok(11) else "red",
        "land": ok(16) or not ok(15),
    }
    c = snap(r, cards=[card(1, "In Review" if ok(7) else "In Progress")])
    now = DUE if ok(19) else DUE - timedelta(hours=1)
    L = cleared()
    L["tasks"][REVIEW]["offered"] = None if ok(17) else HEAD
    L["landed"] = [] if ok(15) else [{**landing(9, "s9"), "reverted": True}]
    if not ok(18):
        L["landed"] += [
            landing(n, f"s{n}", at=now.isoformat(), repo="o/elsewhere")
            for n in range(3)
        ]
    return c, L, now


class LandGatePlanTest(unittest.TestCase):
    def holds(self, expected, c, L=None, now=DUE):
        result = plan(c, cleared() if L is None else L, now)
        self.assertEqual((lands(result), why(result)), ([], [(12, expected)]))

    def test_a_cleared_pull_request_lands_a_day_after_its_verdict(self):
        L = cleared()
        result = plan(landable(), L, DUE)
        self.assertEqual(
            result["lands"], [{"key": REVIEW, "repo": "o/r", "pr": 12, "head": HEAD}]
        )
        self.assertEqual((result["greenlit"], result["dispatch"]), ([], []))
        self.assertEqual(L["tasks"][REVIEW]["offered"], HEAD)

    def test_a_plan_without_a_land_verdict_lands_nothing(self):
        result = plan(cands(repo()), empty(), NOW)
        self.assertEqual((result["lands"], result["greenlit"]), ([], []))
        for status, note in [
            ("no-land", f"not_trivial {HEAD}"),
            ("failed", "boom"),
            ("land", f"not_trivial {HEAD}"),
        ]:
            with self.subTest(status=status, note=note):
                result = plan(landable(), reviewed(status, note), DUE)
                self.assertEqual((result["lands"], result["greenlit"]), ([], []))

    def test_the_first_rule_that_holds_a_pull_request_is_the_one_reported(self):
        reasons = [
            "verdict is stale",
            "not open",
            "base not the default branch",
            "held by the owner",
            "issue not the owner's",
            "card in progress",
            "split across pull requests",
            "merge state blocked",
            "checks red",
            "default branch red",
            "open feedback",
            "too large",
            "protected path .github/x.yml",
            "paused after a revert",
            "shadow",
            "merge not made",
            "daily limit",
            "lands 2026-10-22T12:00:00+00:00",
        ]
        for passing, expected in enumerate(reasons, 1):
            with self.subTest(expected):
                c, L, now = scene(passing)
                self.holds(expected, c, L, now)
        c, L, now = scene(19)
        self.assertEqual(lands(plan(c, L, now)), [12])

    def test_a_verdict_on_another_head_lands_nothing(self):
        for name, p in [
            ("a newer head", agent_pr(head="b" * 40)),
            ("no head", without(agent_pr(), "head")),
        ]:
            with self.subTest(name):
                self.holds("verdict is stale", landable(p))
        L = cleared()
        del L["tasks"][REVIEW]["head"]
        self.holds("verdict is stale", landable(without(agent_pr(), "head")), L)

    def test_a_pull_request_that_is_not_open_lands_nothing(self):
        for name, p in [
            ("closed", {**agent_pr(), "state": "CLOSED"}),
            ("merged", {**agent_pr(), "state": "MERGED"}),
            ("no state", without(agent_pr(), "state")),
        ]:
            with self.subTest(name):
                self.holds("not open", landable(p))

    def test_only_a_pull_request_onto_the_default_branch_lands(self):
        for name, c in [
            ("another base", landable({**agent_pr(), "base": "release"})),
            ("no base", landable(without(agent_pr(), "base"))),
            ("no default branch", landable(default_branch=None)),
        ]:
            with self.subTest(name):
                self.holds("base not the default branch", c)

    def test_a_pull_request_the_owner_holds_lands_nothing(self):
        for name, p in [
            ("a draft", agent_pr(draft=True)),
            ("agent:hold", agent_pr(labels=["agent:hold"])),
            ("agent:blocked", agent_pr(labels=["agent:blocked"])),
            ("no draft flag", without(agent_pr(), "draft")),
            ("no labels", without(agent_pr(), "labels")),
        ]:
            with self.subTest(name):
                self.holds("held by the owner", landable(p))
        c = landable(agent_pr(labels=["needs-review"]))
        self.assertEqual(lands(plan(c, cleared(), DUE)), [12])

    def test_every_linked_issue_must_be_open_and_written_by_the_owner(self):
        strangers, closed = landable(), landable()
        strangers["repos"][0]["issues"] = [issue(1, author="eve")]
        closed["repos"][0]["issues"] = []
        far = agent_pr(linked_refs=["o/x#5"])
        cases = {
            "someone else's issue": strangers,
            "a closed issue": closed,
            "an issue in a repo out of scope": landable(
                far, cards=[card(1, "In Review"), card(5, "In Review", repo="o/x")]
            ),
            "no linked issue": landable(agent_pr(issues=[])),
            "no owner in the snapshot": without(landable(), "owner"),
            "no owner and a closed issue": without(closed, "owner"),
        }
        for name, c in cases.items():
            with self.subTest(name):
                self.holds("issue not the owner's", c)

    def test_a_finding_lands_only_after_an_act_by_the_owner_on_its_card(self):
        for remembered in (False, True):
            for name, history in OWNER_ACTS.items():
                with self.subTest(name, remembered=remembered):
                    c, L = finding(history, remembered)
                    self.assertEqual(lands(plan(c, L, DUE)), [12])
            for name, history in NO_OWNER_ACT.items():
                for origin in (None, "owner"):
                    with self.subTest(name, remembered=remembered, origin=origin):
                        c, L = finding(history, remembered)
                        L["origins"] = {"o/r#1": origin}
                        self.holds("issue not the owner's", c, L)
        c, L = finding(AGENT_ONLY)
        c["board"]["cards"].append(
            {**twin(1, "Done"), "history": OWNER_ACTS["asked for the triage"]}
        )
        self.holds("issue not the owner's", c, L)

    def test_a_card_whose_history_was_not_read_in_full_shows_no_act(self):
        acted = card(1, "In Review", OWNER_ACTS["asked for the triage"])
        for name, unread in [
            ("the history was cut", {**acted, "history_cut": True}),
            ("no word on the cut", without(acted, "history_cut")),
        ]:
            with self.subTest(name):
                c, L = finding()
                c["board"]["cards"] = [unread]
                self.holds("issue not the owner's", c, L)

    def test_an_act_on_another_issues_card_does_not_cover_a_finding(self):
        acted = OWNER_ACTS["asked for the triage"]
        for name, history, expected in [
            ("the finding's card", acted, ([12], [])),
            ("the other card", AGENT_ONLY, ([], [(12, "issue not the owner's")])),
        ]:
            with self.subTest(name):
                c = landable(
                    agent_pr(issues=[1, 2]),
                    cards=[card(1, "In Review", acted), card(2, "In Review", history)],
                )
                c["repos"][0]["issues"] = [issue(1), found(2)]
                result = plan(c, cleared(), DUE)
                self.assertEqual((lands(result), why(result)), expected)

    def test_each_finding_a_pull_request_closes_needs_its_own_go_ahead(self):
        acted = OWNER_ACTS["asked for the triage"]
        for name, first, second in [
            ("only the first", acted, AGENT_ONLY),
            ("only the second", AGENT_ONLY, acted),
        ]:
            with self.subTest(name):
                c = landable(
                    agent_pr(issues=[1, 2]),
                    cards=[card(1, "In Review", first), card(2, "In Review", second)],
                )
                c["repos"][0]["issues"] = [found(1), found(2)]
                self.holds("issue not the owner's", c)

    def test_a_finding_fixed_on_an_earned_record_lands_while_the_record_holds(self):
        acted = OWNER_ACTS["asked for the triage"]
        held = ([], [(12, "issue not the owner's")])
        for name, origin, landed, reverted, history, expected in [
            ("the record is earned", "finding", earned(), [], AGENT_ONLY, ([12], [])),
            (
                "a finding landing was reverted",
                "finding",
                earned(),
                [100],
                AGENT_ONLY,
                held,
            ),
            ("the record is one short", "finding", earned(4), [], AGENT_ONLY, held),
            (
                "the top-up started it before the record",
                "topup",
                earned(),
                [],
                AGENT_ONLY,
                held,
            ),
            (
                "the owner pulled it back and the top-up picked it again",
                "finding",
                earned(),
                [],
                trail(
                    *TRIAGED,
                    ("In Review", "agent"),
                    ("Backlog", "owner"),
                    *TRIAGED,
                    ("In Review", "agent"),
                ),
                held,
            ),
            (
                "the owner's move overtook a restart after a reply",
                "finding",
                earned(),
                [],
                trail(
                    *TRIAGED,
                    ("Needs info", "agent"),
                    ("Backlog", "owner"),
                    *TRIAGED,
                    ("In Review", "agent"),
                ),
                held,
            ),
            (
                "the agent asked a question and started again on the reply",
                "finding",
                earned(),
                [],
                trail(
                    *TRIAGED, ("Needs info", "agent"), *TRIAGED, ("In Review", "agent")
                ),
                ([12], []),
            ),
            ("no origin on record", None, earned(), [], AGENT_ONLY, held),
            (
                "the owner pulled it back and another user moved it",
                "finding",
                earned(),
                [],
                trail(*TRIAGED, ("Backlog", "owner"), ("In Review", "other")),
                held,
            ),
            (
                "the owner canceled it and another user restarted it",
                "finding",
                earned(),
                [],
                trail(
                    *TRIAGED,
                    ("Needs info", "agent"),
                    ("Canceled", "owner"),
                    ("Needs triage", "other"),
                    ("In Progress", "agent"),
                    ("In Review", "agent"),
                ),
                held,
            ),
            ("no history on the card", "finding", earned(), [], [], held),
            (
                "Linear merged the top-up's two moves into one",
                "finding",
                earned(),
                [],
                [
                    moved("Backlog", "In Progress", "agent"),
                    moved("In Progress", "In Review", "agent"),
                ],
                ([12], []),
            ),
            (
                "Linear merged every move by the agent into one",
                "finding",
                earned(),
                [],
                [moved("Backlog", "In Review", "agent")],
                ([12], []),
            ),
            (
                "Linear merged the moves and the owner pulled the card back",
                "finding",
                earned(),
                [],
                [
                    moved("Backlog", "In Review", "agent"),
                    moved("In Review", "Backlog", "owner"),
                    moved("Backlog", "In Review", "agent"),
                ],
                held,
            ),
            (
                "Linear merged a restart after a reply",
                "finding",
                earned(),
                [],
                [
                    moved("Needs info", "In Review", "agent"),
                ],
                held,
            ),
            (
                "the record is lost but the owner acted",
                "finding",
                earned(),
                [100],
                acted,
                ([12], []),
            ),
        ]:
            with self.subTest(name):
                c, L = finding(history)
                c["repos"].append(elsewhere(reverted=reverted))
                L["origins"], L["landed"] = {"o/r#1": origin}, landed
                result = plan(c, L, DUE)
                self.assertEqual((lands(result), why(result)), expected)

    def test_every_linked_issue_needs_a_card_in_review(self):
        both = agent_pr(issues=[1, 2])
        cases = {
            "no card": (landable(cards=[]), "card none"),
            "in progress": (
                landable(cards=[card(1, "In Progress")]),
                "card in progress",
            ),
            "needs info": (landable(cards=[card(1, "Needs info")]), "card needs info"),
            "done": (landable(cards=[card(1, "Done")]), "card done"),
            "a pull request card": (
                landable(cards=[card(1, "In Review", type="pr")]),
                "card none",
            ),
            "one of two": (
                landable(both, cards=[card(1, "In Review"), card(2, "Needs approval")]),
                "card needs approval",
            ),
            "no board": (without(landable(), "board"), "card none"),
            "moved beside a twin still there": (
                landable(cards=[card(1, "In Review"), twin(1, "Needs info", ["x"])]),
                "card needs info",
            ),
        }
        for name, (c, expected) in cases.items():
            with self.subTest(name):
                self.holds(expected, c)
        c = landable(both)
        self.assertEqual(lands(plan(c, cleared(), DUE)), [12])

    def test_an_issue_split_across_agent_pull_requests_lands_nothing(self):
        self.holds("split across pull requests", landable(agent_pr(12), agent_pr(13)))
        far = ["o/x#5"]
        c = landable(
            agent_pr(12, linked_refs=far),
            agent_pr(13, issues=[], linked_refs=far),
            cards=[card(1, "In Review"), card(5, "In Review", repo="o/x")],
        )
        c["repos"].append(backlog_repo(issue(5), name="o/x"))
        self.holds("split across pull requests", c)
        c = landable()
        c["repos"].append(
            backlog_repo(
                name="o/x", other_prs=[agent_pr(12, issues=[], linked_refs=["o/r#1"])]
            )
        )
        self.holds("split across pull requests", c)
        for name, cut in [
            ("list cut short", {**backlog_repo(name="o/x"), "prs_cut": True}),
            ("list not counted", without(backlog_repo(name="o/x"), "prs_cut")),
        ]:
            with self.subTest(name):
                c = landable()
                c["repos"].append(cut)
                self.holds("pull requests not all read", c)
        c = landable(agent_pr(12), other_pr(13, linked_issues=[1]))
        self.assertEqual(lands(plan(c, cleared(), DUE)), [12])

    def test_only_a_clean_merge_state_lands(self):
        for state in (
            "BLOCKED",
            "BEHIND",
            "DIRTY",
            "UNSTABLE",
            "UNKNOWN",
            "DRAFT",
            "HAS_HOOKS",
        ):
            with self.subTest(state):
                c = landable({**agent_pr(), "merge_state": state})
                self.holds(f"merge state {state.lower()}", c)
        c = landable(without(agent_pr(), "merge_state"))
        self.holds("merge state none", c)

    def test_only_green_required_checks_land(self):
        whole = agent_pr()
        cases = {
            "red": (agent_pr(checks="red"), "checks red"),
            "pending": (agent_pr(checks="pending"), "checks pending"),
            "none required": (agent_pr(checks=None), "checks none"),
            "not read": (
                {**whole, "review": without(whole["review"], "checks")},
                "checks none",
            ),
        }
        for name, (p, expected) in cases.items():
            with self.subTest(name):
                self.holds(expected, landable(p))

    def test_only_a_green_default_branch_lands(self):
        for main in ("red", "pending", None):
            with self.subTest(main):
                c = landable(main=main, has_ci=bool(main))
                self.holds(f"default branch {main or 'none'}", c)

    def test_open_feedback_lands_nothing(self):
        whole = agent_pr()
        cases = {
            "an unresolved thread": agent_pr(unresolved=1),
            "feedback after the review started": agent_pr(
                feedback_at="2026-10-21T13:00:00Z"
            ),
            "threads not read": {
                **whole,
                "review": without(whole["review"], "unresolved"),
            },
            "feedback not read": {
                **whole,
                "review": without(whole["review"], "feedback_at"),
            },
        }
        for name, p in cases.items():
            with self.subTest(name):
                self.holds("open feedback", landable(p))
        c = landable(agent_pr(feedback_at="2026-10-21T11:00:00Z"))
        self.assertEqual(lands(plan(c, cleared(), DUE)), [12])

    def test_feedback_given_while_the_review_ran_lands_nothing(self):
        L = reviewed("land", f"clean {HEAD}", took=timedelta(minutes=20))
        c = landable(agent_pr(feedback_at="2026-10-21T12:10:00Z"))
        self.holds("open feedback", c, L, DUE + timedelta(hours=1))

    def test_a_change_past_ten_files_or_three_hundred_lines_lands_nothing(self):
        names = [f"f{n}.py" for n in range(11)]
        whole = agent_pr()
        cases = {
            "eleven files": agent_pr(changed_files=11, files=names),
            "301 lines": agent_pr(lines=301),
            "files not counted": {
                **whole,
                "review": without(whole["review"], "changed_files"),
            },
            "lines not counted": {
                **whole,
                "review": without(whole["review"], "lines"),
            },
        }
        for name, p in cases.items():
            with self.subTest(name):
                self.holds("too large", landable(p))
        c = landable(agent_pr(changed_files=10, files=names[:10], lines=300))
        self.assertEqual(lands(plan(c, cleared(), DUE)), [12])

    def test_a_change_to_a_protected_path_lands_nothing(self):
        protected, free = PROTECTED_PATHS.split(), FREE_PATHS.split()
        for path in protected:
            with self.subTest(path):
                p = agent_pr(changed_files=2, files=[path, "a.py"])
                self.holds(f"protected path {path}", landable(p))
        for path in free:
            with self.subTest(path):
                c = landable(agent_pr(changed_files=2, files=["a.py", path]))
                self.assertEqual(lands(plan(c, cleared(), DUE)), [12])

    def test_the_old_name_of_a_renamed_file_is_checked_too(self):
        p = agent_pr(files=["docs/new.md", ".github/old.yml"])
        self.holds("protected path .github/old.yml", landable(p))

    def test_a_change_whose_file_names_were_not_all_read_lands_nothing(self):
        whole = agent_pr()
        for name, p in [
            ("no names", {**whole, "review": without(whole["review"], "files")}),
            ("fewer names than files", agent_pr(changed_files=2, files=["a.py"])),
        ]:
            with self.subTest(name):
                self.holds("protected path none", landable(p))

    def test_a_revert_pauses_the_repo_until_the_owner_takes_the_topic_off(self):
        L = cleared()
        L["landed"] = [landing(9, "abc")]
        self.holds("paused after a revert", landable(reverted=[9]), L)
        self.assertEqual(L["landed"], [{**landing(9, "abc"), "reverted": True}])
        self.holds("paused after a revert", landable(), L)
        self.holds("shadow", landable(land=False), L)
        self.assertEqual(L["landed"], [{**landing(9, "abc"), "reverted": False}])
        self.assertEqual(lands(plan(landable(reverted=[9]), L, DUE)), [12])

    def test_a_repo_missing_from_a_snapshot_stays_paused(self):
        paused = {**landing(9, "abc"), "reverted": True}
        for name, c in [
            ("repo not listed", snap(backlog_repo(name="o/other"))),
            ("land topic not read", snap(backlog_repo())),
        ]:
            with self.subTest(name):
                L = empty()
                L["landed"] = [dict(paused)]
                plan(c, L, DUE)
                self.assertEqual(L["landed"], [paused])

    def test_a_reverted_landing_still_counts_toward_the_day_it_was_made(self):
        today = DUE.isoformat()
        there = backlog_repo(issue(2), name="o/x", other_prs=[agent_pr(13, issues=[2])])
        c = snap(
            {**backlog_repo(), "land": False, "reverted": [9]},
            {**there, "land": True},
            cards=[card(2, "In Review", repo="o/x")],
        )
        L = cleared("o/x#13:review")
        L["landed"] = [landing(9, "abc", at=today)] + [
            landing(n, f"s{n}", at=today, repo="o/elsewhere") for n in (10, 11)
        ]
        result = plan(c, L, DUE)
        self.assertEqual((lands(result), why(result)), ([], [(13, "daily limit")]))

    def test_a_reverted_landing_pauses_only_its_own_repo(self):
        there = backlog_repo(issue(2), name="o/x", other_prs=[agent_pr(13, issues=[2])])
        c = snap(
            {**backlog_repo(issue(1), other_prs=[agent_pr()]), "land": True},
            {**there, "land": True, "reverted": [9]},
            cards=[card(1, "In Review"), card(2, "In Review", repo="o/x")],
        )
        L = cleared(REVIEW, "o/x#13:review")
        L["landed"] = [landing(9, "abc", repo="o/x"), landing(9, "def")]
        result = plan(c, L, DUE)
        self.assertEqual(
            (lands(result), why(result)), ([12], [(13, "paused after a revert")])
        )
        self.assertEqual([e.get("reverted") for e in L["landed"]], [True, None])

    def test_a_landing_is_forgotten_after_sixty_days_unless_it_was_reverted(self):
        old = (DUE - timedelta(days=61)).isoformat()
        recent = (DUE - timedelta(days=59)).isoformat()
        L = cleared()
        L["landed"] = [
            landing(7, "s7", at=old, repo="o/x"),
            {**landing(8, "s8", at=old), "reverted": True},
            landing(9, "s9", at=recent, repo="o/x"),
        ]
        plan(landable(), L, DUE)
        self.assertEqual([e["pr"] for e in L["landed"]], [8, 9])

    def test_a_repo_without_the_land_topic_only_gets_shadow_verdicts(self):
        own = "jakob1379/nix-config"
        agents_own = snap(
            {**backlog_repo(issue(1), name=own, other_prs=[agent_pr()]), "land": True},
            cards=[card(1, "In Review", repo=own)],
        )
        cases = {
            "no topic": (reviewable(), cleared()),
            "topic off": (landable(land=False), cleared()),
            "the agent's own repo": (agents_own, cleared(f"{own}#12:review")),
        }
        for name, (c, L) in cases.items():
            with self.subTest(name):
                self.holds("shadow", c, L)

    def test_a_merge_that_was_offered_and_not_made_waits_for_a_new_head(self):
        L, c = cleared(), landable()
        self.assertEqual(lands(plan(c, L, DUE)), [12])
        self.holds("merge not made", c, L)
        again = "b" * 40
        start(L, REVIEW, "t", DUE)
        finish(L, REVIEW, "land", f"clean {again}", DUE)
        result = plan(landable(agent_pr(head=again)), L, DUE + backlog.LAND_DELAY)
        self.assertEqual(
            result["lands"], [{"key": REVIEW, "repo": "o/r", "pr": 12, "head": again}]
        )

    def test_three_pull_requests_land_in_a_copenhagen_day_oldest_verdict_first(self):
        c = spread(12, 13, 14)
        last_night, today = "2026-10-21T22:30:00+00:00", "2026-10-22T08:00:00+00:00"
        cases = {
            "none today": ([], [13, 14, 12], []),
            "one today": ([today], [13, 14], [12]),
            "two since midnight in Copenhagen": ([last_night, today], [13], [14, 12]),
            "three today": ([today] * 3, [], [13, 14, 12]),
            "three yesterday": (["2026-10-21T21:59:00+00:00"] * 3, [13, 14, 12], []),
        }
        for name, (merged, landing_now, waiting) in cases.items():
            with self.subTest(name):
                L = cleared("o/r13#13:review", "o/r14#14:review", REVIEW)
                L["tasks"] = dict(sorted(L["tasks"].items()))
                L["landed"] = [
                    landing(n, f"s{n}", at=at, repo="o/elsewhere")
                    for n, at in enumerate(merged)
                ]
                result = plan(c, L, DUE)
                self.assertEqual(
                    (lands(result), why(result)),
                    (landing_now, [(n, "daily limit") for n in waiting]),
                )

    def test_today_is_the_copenhagen_day_of_the_plan(self):
        now = datetime(2026, 10, 22, 22, 30, tzinfo=UTC)
        for at, expected in [
            ("2026-10-22T10:00:00+00:00", ([12], [])),
            ("2026-10-22T22:10:00+00:00", ([], [(12, "daily limit")])),
        ]:
            with self.subTest(at):
                L = cleared()
                L["landed"] = [
                    landing(n, f"s{n}", at=at, repo="o/elsewhere") for n in range(3)
                ]
                result = plan(landable(), L, now)
                self.assertEqual((lands(result), why(result)), expected)

    def test_one_pull_request_lands_per_repo_in_a_plan(self):
        c = landable(agent_pr(12), agent_pr(13, issues=[2]))
        L = cleared("o/r#13:review", REVIEW)
        result = plan(c, L, DUE)
        self.assertEqual(
            (lands(result), why(result)), ([13], [(12, "default branch pending")])
        )
        self.assertIsNone(L["tasks"][REVIEW].get("offered"))

    def test_a_held_verdict_is_new_once(self):
        L = cleared()
        shadow = landable(land=False)
        seen = [plan(shadow, L, DUE)["greenlit"][0]["new"] for _ in range(2)]
        self.assertEqual(seen, [True, False])
        (held,) = plan(landable(agent_pr(lines=5000)), L, DUE)["greenlit"]
        self.assertEqual((held["why"], held["new"]), ("too large", True))

    def test_a_pull_request_waits_a_day_after_its_verdict(self):
        soon = DUE - timedelta(minutes=1)
        self.holds("lands 2026-10-22T12:00:00+00:00", landable(), now=soon)


class FindingRecordTest(unittest.TestCase):
    def fix(self, L, opened=None, land=True):
        c = snap({**backlog_repo(opened or found(1)), "land": land}, cards=[card(1)])
        first = plan(c, L, NOW)
        (task,) = first["dispatch"]
        finish(L, task["key"], "fix-pending", "https://github.com/o/r/pull/12", NOW)
        c["board"]["cards"] = [
            working(card(1, "Needs triage", trail(("Needs triage", "agent"))))
        ]
        (op,) = plan(c, L, NOW)["card_ops"]
        return first["findings"], task["origin"], op["to"]

    def test_five_clean_landings_of_findings_let_the_topup_fix_a_finding(self):
        old = (NOW - backlog.LAND_RECORD - timedelta(hours=1)).isoformat()
        cases = {
            "five clean landings": (earned(), 5),
            "six": (earned(6), 6),
            "four": (earned(4), 4),
            "one with no merge commit": ([*earned(4), *earned(1, sha=None)], 4),
            "one older than sixty days": ([*earned(4), *earned(1, at=old)], 4),
            "one not for a finding": ([*earned(4), *earned(1, finding=False)], 4),
            "one from before findings were marked": (
                [*earned(4), landing(9, "s9", repo="o/elsewhere")],
                4,
            ),
        }
        for name, (landed, record) in cases.items():
            with self.subTest(name):
                L = empty()
                L["landed"] = landed
                route = (
                    ("finding", "In Review")
                    if record >= 5
                    else (
                        "topup",
                        "Needs approval",
                    )
                )
                self.assertEqual(self.fix(L), ({"record": record, "needed": 5}, *route))

    def after(self, L, now, cards=(), **there):
        here = {**backlog_repo(found(1)), "land": True}
        result = plan(snap(here, elsewhere(**there), cards=cards), L, now)
        return result["findings"]["record"], picked(result)

    def test_a_reverted_landing_resets_the_record_before_the_topup_decides(self):
        lost = (0, [(1, "triage", "topup")])
        for name, reverted, expected in [
            ("a finding landing", [100], lost),
            ("a landing for an issue the owner wrote", [9], lost),
            ("no landing", [], (5, [(1, "triage", "finding")])),
        ]:
            with self.subTest(name):
                L = empty()
                L["landed"] = [*earned(), landing(9, "s9", repo="o/elsewhere")]
                seen = self.after(L, NOW, [card(1)], reverted=reverted)
                self.assertEqual(seen, expected)

    def test_a_clock_that_steps_back_does_not_move_the_reset_earlier(self):
        L = empty()
        L["landed"] = [
            *earned(),
            landing(8, "s8", repo="o/elsewhere"),
            landing(9, "s9", repo="o/elsewhere"),
        ]
        self.after(L, NOW, [card(1)], reverted=[9])
        since = L["findings_since"]
        self.after(L, NOW - timedelta(days=30), [card(1)], reverted=[8, 9])
        self.assertEqual(L["findings_since"], since)

    def test_a_lost_record_stays_lost_when_the_pause_is_lifted_and_the_landing_is_gone(
        self,
    ):
        day = timedelta(days=1)
        first = landing(9, "s9", at=(NOW - 50 * day).isoformat(), repo="o/elsewhere")
        L = empty()
        L["landed"] = [
            {**first, "finding": True},
            *earned(at=(NOW - 2 * day).isoformat()),
        ]
        seen = [
            self.after(L, NOW - day),
            self.after(L, NOW, reverted=[9]),
            self.after(L, NOW + day, reverted=[9], land=False),
            self.after(L, NOW + 11 * day, reverted=[9]),
            self.after(L, NOW + 12 * day, [card(1)], reverted=[9]),
        ]
        self.assertEqual(
            seen, [(6, []), (0, []), (0, []), (0, []), (0, [(1, "triage", "topup")])]
        )
        self.assertEqual([e["pr"] for e in L["landed"]], [100, 101, 102, 103, 104])

    def test_a_second_revert_resets_the_record_again(self):
        hour = timedelta(hours=1)
        L = empty()
        L["landed"] = earned()
        self.after(L, NOW, reverted=[100])
        L["landed"] += [
            {**landing(200 + i, f"t{i}", (NOW + hour).isoformat()), "finding": True}
            for i in range(5)
        ]
        there = {"prs_cut": False}
        self.assertEqual(self.after(L, NOW + 2 * hour, reverted=[100], **there)[0], 5)
        L["landed"][-1]["repo"] = "o/elsewhere"
        seen = self.after(L, NOW + 3 * hour, [card(1)], reverted=[100, 204])
        self.assertEqual(seen, (0, [(1, "triage", "topup")]))

    def test_a_landing_stamped_ahead_of_the_clock_does_not_outlive_the_reset(self):
        L = empty()
        L["landed"] = earned(at=(NOW + timedelta(days=2)).isoformat())
        seen = self.after(L, NOW, [card(1)], reverted=[100])
        self.assertEqual(seen, (0, [(1, "triage", "topup")]))

    def test_only_findings_that_land_after_the_revert_was_seen_earn_the_record_again(
        self,
    ):
        later = NOW + timedelta(hours=1)
        L = empty()
        L["landed"] = earned()
        self.assertEqual(self.after(L, NOW, reverted=[100]), (0, []))
        L["landed"] += [
            *earned(1, repo="o/same", at=NOW.isoformat()),
            *earned(4, repo="o/later", at=later.isoformat()),
        ]
        self.assertEqual(self.after(L, later, reverted=[100]), (4, []))
        L["landed"] += earned(1, repo="o/last", at=later.isoformat())
        seen = self.after(L, later, [card(1)], reverted=[100])
        self.assertEqual(seen, (5, [(1, "triage", "finding")]))

    def test_only_a_finding_in_a_repo_that_lands_is_fixed_without_the_owner(self):
        unlocked = ("finding", "In Review")
        locked = ("topup", "Needs approval")
        cases = {
            "a finding the scan marked": ({}, {}, unlocked),
            "a finding the ledger remembers": (
                {"found": ["o/r#1"]},
                {"opened": issue(1)},
                unlocked,
            ),
            "an issue the owner wrote": ({}, {"opened": issue(1)}, locked),
            "a repo in shadow mode": ({}, {"land": False}, locked),
            "a repo with no land flag": ({}, {"land": None}, locked),
        }
        for name, (remembered, scene, expected) in cases.items():
            with self.subTest(name):
                L = {**empty(), **remembered, "landed": earned()}
                self.assertEqual(self.fix(L, **scene)[1:], expected)

    def test_a_finding_fixed_on_an_earned_record_lands_with_no_act_by_the_owner(self):
        L = empty()
        L["landed"] = earned()
        self.assertEqual(self.fix(L)[1:], ("finding", "In Review"))
        L["tasks"].update(cleared()["tasks"])
        c, _ = finding(AGENT_ONLY)
        self.assertEqual(lands(plan(c, L, DUE)), [12])

    def test_a_triage_started_on_the_record_runs_as_a_topup_once_the_unlock_is_gone(
        self,
    ):
        key = "o/r#1:triage"
        started = trail(("Needs triage", "agent"))
        asked_back = trail(*TRIAGED, ("Needs info", "agent"))
        replied = {**found(1), "comments": [comment(OWNER, "2026-10-21T11:00:00Z")]}
        scenes = {
            "a retried run": (found(1), working(card(1, "Needs triage", started)), 1),
            "a card still in Needs triage": (
                found(1),
                card(1, "Needs triage", started),
                0,
            ),
            "a new triage after the owner's reply": (
                replied,
                card(1, "Needs info", asked_back),
                0,
            ),
        }
        for scene, (opened, c1, failed) in scenes.items():
            for name, landed, land, origin in [
                ("the unlock holds", earned(), True, "finding"),
                ("the record is lost", earned(4), True, "topup"),
                ("the repo no longer lands", earned(), False, "topup"),
            ]:
                with self.subTest(scene, state=name):
                    L = empty()
                    L["origins"], L["landed"] = {"o/r#1": "finding"}, landed
                    for _ in range(failed):
                        start(L, key, "t", NOW - timedelta(hours=2))
                        finish(L, key, "failed", "boom", NOW - timedelta(hours=1))
                    c = snap({**backlog_repo(opened), "land": land}, cards=[c1])
                    self.assertEqual(picked(plan(c, L, NOW)), [(1, "triage", origin)])
                    self.assertEqual(L["origins"], {"o/r#1": origin})

    def test_a_fix_that_ends_after_the_unlock_is_gone_waits_for_the_owner(self):
        for name, landed, land, expected in [
            ("the unlock holds", earned(), True, ("In Review", "finding")),
            ("the record is lost", earned(4), True, ("Needs approval", "topup")),
            ("the repo no longer lands", earned(), False, ("Needs approval", "topup")),
        ]:
            with self.subTest(name):
                L = empty()
                L["landed"] = earned()
                c = snap({**backlog_repo(found(1)), "land": True}, cards=[card(1)])
                (task,) = plan(c, L, NOW)["dispatch"]
                self.assertEqual(task["origin"], "finding")
                finish(L, task["key"], "fix-pending", "https://x/pull/12", NOW)
                L["landed"], c["repos"][0]["land"] = landed, land
                c["board"]["cards"] = [
                    working(card(1, "Needs triage", trail(("Needs triage", "agent"))))
                ]
                (op,) = plan(c, L, NOW)["card_ops"]
                self.assertEqual((op["to"], L["origins"]["o/r#1"]), expected)

    def test_a_topup_fix_for_a_finding_waits_for_the_owner_and_does_not_land(self):
        L = empty()
        L["landed"] = earned(4)
        self.assertEqual(self.fix(L)[1:], ("topup", "Needs approval"))
        L["tasks"].update(cleared()["tasks"])
        for name, status, last in [
            ("waiting for approval", "Needs approval", ("Needs approval", "agent")),
            ("put in review by another user", "In Review", ("In Review", "other")),
            ("put in review by the agent", "In Review", ("In Review", "agent")),
        ]:
            with self.subTest(name):
                c, _ = finding(trail(*TRIAGED, last), status=status)
                result = plan(c, L, DUE)
                self.assertEqual(
                    (lands(result), why(result)),
                    ([], [(12, "issue not the owner's")]),
                )
                self.assertEqual(L["origins"], {"o/r#1": "topup"})


def run(name, conclusion, started="2026-10-21T10:00:00Z", status="COMPLETED"):
    return {
        "__typename": "CheckRun",
        "name": name,
        "conclusion": conclusion,
        "status": status,
        "startedAt": started,
    }


def ctx(state):
    return {"__typename": "StatusContext", "context": "ci", "state": state}


class RequiredStateTest(unittest.TestCase):
    def test_missing_required_check_is_pending(self):
        self.assertEqual(required_state([run("lint", "SUCCESS")], ["test"]), "pending")

    def test_latest_rerun_wins(self):
        nodes = [
            run("test", "SUCCESS", "2026-10-21T11:00:00Z"),
            run("test", "FAILURE", "2026-10-21T10:00:00Z"),
        ]
        self.assertEqual(required_state(nodes, ["test"]), "green")
        nodes = [
            run("test", "SUCCESS", "2026-10-21T10:00:00Z"),
            run("test", "FAILURE", "2026-10-21T11:00:00Z"),
        ]
        self.assertEqual(required_state(nodes, ["test"]), "red")

    def test_status_context_counts(self):
        self.assertEqual(required_state([ctx("SUCCESS")], ["ci"]), "green")
        self.assertEqual(required_state([ctx("PENDING")], ["ci"]), "pending")
        self.assertEqual(required_state([ctx("EXPECTED")], ["ci"]), "pending")
        self.assertEqual(required_state([ctx("ERROR")], ["ci"]), "red")

    def test_neutral_and_skipped_pass_in_progress_is_pending(self):
        nodes = [
            run("a", "NEUTRAL"),
            run("b", "SKIPPED"),
            run("c", None, status="IN_PROGRESS"),
        ]
        self.assertEqual(required_state(nodes, ["a", "b"]), "green")
        self.assertEqual(required_state(nodes, ["a", "c"]), "pending")
        self.assertIsNone(required_state(nodes, []))


class IsMajorTest(unittest.TestCase):
    def test_is_major(self):
        self.assertTrue(is_major("Bump requests from 1.9.2 to 2.0.0"))
        self.assertFalse(is_major("Bump ruff from 4.1 to 4.2"))
        self.assertTrue(is_major("Bump actions/checkout from v3 to v4"))
        self.assertFalse(is_major("Bump nixpkgs from abc123 to def456"))
        group = "Bumps the python group with 2 updates\nUpdates `a` from 1.0.0 to 1.1.0\nUpdates `b` from 1.4 to 2.0"
        self.assertTrue(is_major(group))
        self.assertFalse(is_major("Bumps the nix group"))
        self.assertFalse(is_major("Bump nixpkgs from 3f2a1c4 to 7b9e0d1"))
        self.assertTrue(is_major("Bump x from 1.0.0-rc.1 to 2.0.0."))


def bump(number, title, body="", files=("uv.lock",)):
    return {
        "number": number,
        "title": title,
        "body": body,
        "files": {"nodes": [{"path": f} for f in files]},
    }


class CoveringPrTest(unittest.TestCase):
    def test_covering_pr_matches_whole_package_names(self):
        prs = [
            bump(8, "Bump idna-ssl from 1.0 to 1.1"),
            bump(5, "Bump the python group", "Updates `IDNA` from 3.6 to 3.7"),
            bump(3, "Bump @babel/core from 7.1 to 7.2"),
        ]
        self.assertEqual(covering_pr("idna", "uv.lock", prs), 5)
        self.assertEqual(covering_pr("@babel/core", "uv.lock", prs), 3)
        self.assertIsNone(covering_pr("ssl", "uv.lock", prs))

    def test_covering_pr_changes_a_file_beside_the_alerts_lockfile(self):
        npm = bump(4, "Bump xy from 1.0.0 to 1.1.0", files=["web/app/package.json"])
        self.assertEqual(covering_pr("xy", "web/app/package-lock.json", [npm]), 4)
        self.assertIsNone(covering_pr("xy", "web/docs/package-lock.json", [npm]))
        self.assertIsNone(covering_pr("xy", "package-lock.json", [npm]))
        unread = {**npm, "files": None}
        self.assertIsNone(covering_pr("xy", "web/app/package-lock.json", [unread]))


class ReviewFixTest(unittest.TestCase):
    def test_fix_main_survives_pending_main(self):
        L = empty()
        start(L, "o/r:fix-main", "t", NOW)
        finish(L, "o/r:fix-main", "blocked", "needs owner", NOW)
        plan(cands(repo(main="pending")), L, NOW)
        result = plan(cands(repo(main="red")), L, NOW)
        self.assertEqual(keys(result), [])
        self.assertEqual(L["tasks"]["o/r:fix-main"]["status"], "blocked")

    def test_blocked_fix_main_ends_when_a_newer_commit_is_pending(self):
        fix = "https://github.com/o/r/pull/9 fixes main"
        for note, head_at, main, kept in [
            ("rerun the job", NOW + timedelta(hours=1), "pending", False),
            ("rerun the job", NOW - timedelta(hours=1), "pending", True),
            ("rerun the job", NOW + timedelta(hours=1), "red", True),
            (fix, NOW + timedelta(hours=1), "pending", True),
        ]:
            with self.subTest(note=note, head_at=head_at, main=main):
                L = empty()
                start(L, "o/r:fix-main", "t", NOW)
                finish(L, "o/r:fix-main", "blocked", note, NOW)
                card = owner_card(
                    "d-1",
                    f"o/r:fix-main — {note}",
                    "Needs info",
                    ["kind: dependency", "repo: r"],
                )
                c = snap(backlog_repo(prs=[], other_prs=[]), cards=[card])
                c["repos"][0].update(main=main, head_at=head_at.isoformat())
                result = plan(c, L, NOW + timedelta(hours=2))
                self.assertEqual("o/r:fix-main" in L["tasks"], kept)
                self.assertEqual(close("d-1") in result["card_ops"], not kept)

    def test_release_notes_and_boilerplate_do_not_count_as_coverage(self):
        body = (
            "Bumps [requests](https://github.com/psf/requests) from 2.31.0 to 2.32.0.\n"
            "<details><summary>Release notes</summary>Pin urllib3 below 3.</details>\n"
            "- `@dependabot merge` will merge this PR after your CI passes on it"
        )
        prs = [bump(4, "Bump requests from 2.31.0 to 2.32.0", body)]
        self.assertEqual(covering_pr("requests", "uv.lock", prs), 4)
        self.assertIsNone(covering_pr("urllib3", "uv.lock", prs))
        self.assertIsNone(covering_pr("merge", "uv.lock", prs))

    def test_pr_covering_critical_alert_is_not_held(self):
        c = cands(
            repo(
                main="red",
                prs=[pr(7), pr(8)],
                alerts=[alert("x", "critical", covered_by_pr=7)],
            )
        )
        result = plan(c, empty(), NOW)
        self.assertEqual(keys(result), ["o/r#7", "o/r:fix-main"])
        self.assertEqual(result["held"], ["o/r#8"])


SCRIPT = Path(__file__).with_name("backlog.py")


NO_COMMENTS = {
    "data": {"repository": {"issueOrPullRequest": {"comments": {"nodes": []}}}}
}
GH_STUB = f"""#!/bin/sh
[ "$2" = graphql ] && echo '{json.dumps(NO_COMMENTS)}' && exit
echo "$@" >> "$(dirname "$0")/calls"
echo '{{"id": 7}}'
"""


def cli_env(ledger_path):
    stub = Path(ledger_path).with_name("bin")
    stub.mkdir(exist_ok=True)
    (stub / "gh").write_text(GH_STUB)
    (stub / "gh").chmod(0o755)
    return {
        **os.environ,
        "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}",
        "BACKLOG_LEDGER": str(ledger_path),
        "BACKLOG_WORK": str(Path(ledger_path).with_name("work")),
    }


def cli(ledger_path, *args):
    return subprocess.run(
        [sys.executable, SCRIPT, *args],
        env=cli_env(ledger_path),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


class CliTest(unittest.TestCase):
    def test_plan_claims_then_start_and_finish_persist(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(cands(repo(prs=[pr(1)]))))
            out = json.loads(cli(path, "plan", str(cpath), "thread-1"))
            self.assertEqual(
                [(t["key"], t["attempt"]) for t in out["dispatch"]], [("o/r#1", 1)]
            )
            claimed = json.loads(cli(path, "running"))
            self.assertEqual(
                [(t["key"], t["task_id"], t["thread_id"]) for t in claimed],
                [("o/r#1", "", "thread-1")],
            )
            lock = Path(d, "work", "o-r-1.lock")
            cli(path, "start", "o/r#1", "task-abc")
            self.assertEqual(
                {
                    k: v
                    for k, v in json.loads(lock.read_text()).items()
                    if k != "started"
                },
                {"key": "o/r#1", "thread_id": "thread-1", "task_id": "task-abc"},
            )
            Path(d, "work", "o-r-1").mkdir()
            out = cli(path, "finish", "o/r#1", "done", "merged")
            entry = json.loads(path.read_text())["tasks"]["o/r#1"]
            self.assertEqual(out.strip(), "done")
            self.assertEqual(
                (entry["status"], entry["task_id"], entry["thread_id"], entry["note"]),
                ("done", "task-abc", "thread-1", "merged"),
            )
            self.assertEqual(list(Path(d, "work").iterdir()), [])

    def test_each_triage_outcome_becomes_its_card_move(self):
        expected = {
            "fix-pending": mv(5, "In Review"),
            "needs-approval": mv(5, "Needs approval"),
            "needs-repro": mv(5, "Needs info", add=["needs-repro"]),
            "unable-to-fix": mv(5, "Needs info", add=["unable-to-fix"]),
            "not-actionable": {"op": "close", "card": "card-5", "to": "Canceled"},
        }
        for outcome, op in expected.items():
            with self.subTest(outcome), tempfile.TemporaryDirectory() as d:
                path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
                cpath.write_text(
                    json.dumps(snap(backlog_repo(issue(5)), cards=[asked(5)]))
                )
                out = json.loads(cli(path, "plan", str(cpath), "th"))
                self.assertEqual(keys(out), ["o/r#5:triage"])
                self.assertEqual(out["card_ops"], [mv(5, "In Progress")])
                cli(path, "start", "o/r#5:triage", "task-1")
                self.assertEqual(
                    cli(path, "finish", "o/r#5:triage", outcome, "note").strip(),
                    outcome,
                )
                entry = json.loads(path.read_text())["tasks"]["o/r#5:triage"]
                self.assertEqual(entry["status"], outcome)
                cpath.write_text(
                    json.dumps(snap(backlog_repo(issue(5)), cards=[working(asked(5))]))
                )
                out = json.loads(cli(path, "plan", str(cpath), "th"))
                self.assertEqual((out["dispatch"], out["card_ops"]), ([], [op]))

    def test_a_dependency_status_on_a_backlog_task_counts_as_a_failure(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(snap(backlog_repo(issue(5)), cards=[asked(5)])))
            cli(path, "plan", str(cpath), "th")
            cli(path, "start", "o/r#5:triage", "task-1")
            self.assertEqual(
                cli(path, "finish", "o/r#5:triage", "done", "x").strip(), "failed"
            )
            cpath.write_text(
                json.dumps(snap(backlog_repo(issue(5)), cards=[working(asked(5))]))
            )
            out = json.loads(cli(path, "plan", str(cpath), "th"))
            self.assertEqual(
                [(t["key"], t["attempt"]) for t in out["dispatch"]],
                [("o/r#5:triage", 2)],
            )

    def test_live_lock_blocks_dispatch_and_stale_lock_is_cleaned_up(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath, work = (
                Path(d, "ledger.json"),
                Path(d, "c.json"),
                Path(d, "work"),
            )
            cpath.write_text(json.dumps(cands(repo(prs=[pr(1), pr(2)]))))
            work.mkdir()
            now = datetime.now(UTC).isoformat()
            for key, slug, started in [
                ("o/r#1", "o-r-1", now),
                ("o/r#2", "o-r-2", "2026-01-01T00:00:00+00:00"),
            ]:
                lock = {"key": key, "thread_id": "x", "task_id": "", "started": started}
                Path(work, f"{slug}.lock").write_text(json.dumps(lock))
                Path(work, slug).mkdir()
            Path(work, "orphan").mkdir()
            Path(work, ".claude").mkdir()
            out = json.loads(cli(path, "plan", str(cpath), "th"))
            self.assertEqual([t["key"] for t in out["dispatch"]], ["o/r#2"])
            self.assertEqual(out["stale_locks"], ["o/r#2"])
            self.assertFalse(Path(work, "o-r-2").exists())
            self.assertFalse(Path(work, "orphan").exists())
            self.assertTrue(Path(work, "o-r-1").exists())
            self.assertTrue(Path(work, ".claude").exists())
            self.assertEqual(
                json.loads(Path(work, "o-r-2.lock").read_text())["thread_id"], "th"
            )

    def test_plan_survives_an_unreadable_lock_and_clears_it_after_the_time_out(self):
        for content in ("", '{\n  "key": "o/r#1",\n  "thr'):
            with self.subTest(content), tempfile.TemporaryDirectory() as d:
                path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
                cpath.write_text(json.dumps(cands(repo(prs=[pr(1)]))))
                cli(path, "plan", str(cpath), "th")
                cli(path, "start", "o/r#1", "task-1")
                lock, clone = Path(d, "work", "o-r-1.lock"), Path(d, "work", "o-r-1")
                lock.write_text(content)
                clone.mkdir()
                out = json.loads(cli(path, "plan", str(cpath), "th"))
                self.assertEqual((out["dispatch"], out["stale_locks"]), ([], []))
                self.assertTrue(lock.exists() and clone.exists())
                old = (datetime.now(UTC) - timedelta(hours=7)).timestamp()
                os.utime(lock, (old, old))
                out = json.loads(cli(path, "plan", str(cpath), "th"))
                self.assertEqual((out["dispatch"], out["stale_locks"]), ([], ["o-r-1"]))
                self.assertFalse(lock.exists() or clone.exists())

    def test_a_plan_whose_write_fails_leaves_no_lockfile(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(cands(repo(prs=[pr(1)]))))

            def full_disk(file, *_, **__):
                file.touch()
                raise OSError("full")

            with (
                mock.patch.object(backlog, "LEDGER", path),
                mock.patch.object(backlog, "WORK", Path(d, "work")),
                mock.patch.object(Path, "write_text", full_disk),
                mock.patch.object(sys, "argv", ["backlog.py", "plan", str(cpath), "t"]),
                self.assertRaises(OSError),
            ):
                backlog.main()
            self.assertEqual(list(Path(d, "work").glob("*.lock")), [])
            out = json.loads(cli(path, "plan", str(cpath), "th"))
            self.assertEqual(keys(out), ["o/r#1"])

    def test_plan_prints_result_and_saves_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(cands(repo(prs=[pr(1)]))))
            L = empty()
            start(L, "o/r#9", "t", NOW)
            finish(L, "o/r#9", "done", "", NOW)
            path.write_text(json.dumps(L))
            out = json.loads(cli(path, "plan", str(cpath), "th"))
            self.assertEqual([t["key"] for t in out["dispatch"]], ["o/r#1"])
            self.assertEqual(out["resolved"], ["o/r#9"])
            self.assertEqual(list(json.loads(path.read_text())["tasks"]), ["o/r#1"])

    def test_start_rejects_a_key_that_is_not_claimed(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "ledger.json")
            env = cli_env(path)
            r = subprocess.run(
                [sys.executable, SCRIPT, "start", "o/r#1", "t"],
                env=env,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(r.returncode, 0)

    def test_running_lists_tasks_with_overdue_flag(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "ledger.json")
            L = empty()
            start(L, "o/r#1", "old", datetime(2026, 1, 1, tzinfo=UTC))
            start(L, "o/r#2", "new", datetime.now(UTC), "th-2")
            path.write_text(json.dumps(L))
            out = json.loads(cli(path, "running"))
            self.assertEqual(
                [(t["key"], t["task_id"], t["thread_id"], t["overdue"]) for t in out],
                [("o/r#1", "old", "", True), ("o/r#2", "new", "th-2", False)],
            )

    def test_overlapping_plans_dispatch_each_task_once(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            # Many candidates make each plan slow enough for the runs to overlap.
            cpath.write_text(json.dumps(cands(repo(prs=[pr(n) for n in range(5000)]))))
            env = cli_env(path)
            procs = [
                subprocess.Popen(
                    [sys.executable, SCRIPT, "plan", str(cpath), f"th{n}"],
                    env=env,
                    stdout=subprocess.PIPE,
                )
                for n in range(10)
            ]
            dispatched = [
                t["key"]
                for p in procs
                for t in json.loads(p.communicate()[0])["dispatch"]
            ]
            self.assertEqual(len(dispatched), 3)
            self.assertEqual(len(set(dispatched)), 3)

    def test_finish_reads_note_from_stdin(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "ledger.json")
            L = empty()
            start(L, "o/r#1", "t", NOW)
            path.write_text(json.dumps(L))
            env = cli_env(path)
            note = "it's $(rm -rf /) `x`"
            subprocess.run(
                [sys.executable, SCRIPT, "finish", "o/r#1", "done", "-"],
                input=note,
                env=env,
                text=True,
                check=True,
            )
            self.assertEqual(
                json.loads(path.read_text())["tasks"]["o/r#1"]["note"], note
            )

    def test_apply_with_no_card_ops_needs_no_tracker(self):
        with tempfile.TemporaryDirectory() as d:
            ppath = Path(d, "plan.json")
            ppath.write_text(json.dumps({"dispatch": [], "card_ops": []}))
            out = subprocess.run(
                [sys.executable, SCRIPT, "apply", str(ppath)],
                env={**os.environ, "HOME": d},
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            self.assertEqual(
                json.loads(out),
                {
                    "applied": [],
                    "pending": [],
                    "error": None,
                    "missing_labels": {},
                    "release": [],
                },
            )

    def test_a_review_verdict_is_planned_started_and_recorded(self):
        url = "https://github.com/o/r/pull/12"
        for status, note in [
            ("land", f"clean {HEAD} {url}; converged"),
            ("no-land", f"off_plan {HEAD} {url}; too wide"),
        ]:
            with self.subTest(status), tempfile.TemporaryDirectory() as d:
                path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
                cpath.write_text(json.dumps(reviewable()))
                out = json.loads(cli(path, "plan", str(cpath), "th"))
                self.assertEqual(rounds(out), [(REVIEW, 1)])
                self.assertTrue(Path(d, "work", "o-r-12-review.lock").exists())
                cli(path, "start", REVIEW, "task-1")
                done = cli(path, "finish", REVIEW, "--task", "task-1", status, note)
                self.assertEqual(done.strip(), status)
                entry = json.loads(path.read_text())["tasks"][REVIEW]
                self.assertEqual(
                    (entry["status"], entry["head"], entry["note"]),
                    (status, HEAD, note),
                )
                self.assertEqual(list(Path(d, "work").iterdir()), [])

    def test_a_result_from_a_replaced_review_run_is_refused(self):
        note = f"clean {HEAD}"
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(reviewable()))
            cli(path, "plan", str(cpath), "th")
            self.assertEqual(
                cli(path, "finish", REVIEW, "failed", "never started").strip(), "failed"
            )
            cli(path, "plan", str(cpath), "th")
            cli(path, "start", REVIEW, "task-A")
            cli(path, "finish", REVIEW, "--task", "task-A", "failed", "lost task")
            out = json.loads(cli(path, "plan", str(cpath), "th"))
            self.assertEqual(rounds(out), [(REVIEW, 3)])
            cli(path, "start", REVIEW, "task-B")
            lock = Path(d, "work", "o-r-12-review.lock")
            for stale in (["--task", "task-A"], []):
                with (
                    self.subTest(stale),
                    self.assertRaises(subprocess.CalledProcessError) as refused,
                ):
                    cli(path, "finish", REVIEW, *stale, "land", note)
                self.assertIn(
                    f"{REVIEW} is run by another task, so this result is dropped",
                    refused.exception.stderr,
                )
                entry = json.loads(path.read_text())["tasks"][REVIEW]
                self.assertEqual(
                    (entry["status"], entry["task_id"]), ("running", "task-B")
                )
                self.assertTrue(lock.exists())
            self.assertEqual(
                cli(path, "finish", REVIEW, "--task", "task-B", "land", note).strip(),
                "land",
            )
            self.assertFalse(lock.exists())

    def test_plan_prints_the_findings_record(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            L = empty()
            L["landed"] = earned(at=datetime.now(UTC).isoformat())
            path.write_text(json.dumps(L))
            cpath.write_text(json.dumps(cands(repo())))
            out = json.loads(cli(path, "plan", str(cpath), "th"))
            self.assertEqual(out["findings"], {"record": 5, "needed": 5})

    def test_plan_prints_what_lands_and_saves_what_it_offered(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            path.write_text(json.dumps(cleared()))
            cpath.write_text(json.dumps(landable()))
            out = json.loads(cli(path, "plan", str(cpath), "th"))
            self.assertEqual(
                (out["lands"], out["greenlit"]),
                ([{"key": REVIEW, "repo": "o/r", "pr": 12, "head": HEAD}], []),
            )
            entry = json.loads(path.read_text())["tasks"][REVIEW]
            self.assertEqual(entry["offered"], HEAD)


def linear_reply(body: dict):
    r = mock.MagicMock()
    r.__enter__.return_value.read.return_value = json.dumps({"data": body}).encode()
    return r


def rate_limited(url, *_):
    return urllib.error.HTTPError(
        url, 429, "ratelimited", Message(), io.BytesIO(b"ratelimit exceeded")
    )


ACTOR_IDS = {"agent": "agent", "owner": "u0", "other": "eve"}


class FakeLinear:
    def __init__(
        self,
        link_limited=False,
        link_fails=False,
        cards=(),
        owners=1,
        labels_refused=False,
    ):
        self.calls, self.link_limited, self.n = [], link_limited, 0
        self.inputs, self.labels_refused = [], labels_refused
        self.link_fails, self.cards, self.owners = link_fails, cards, owners

    def __call__(self, req, timeout=None):
        body = json.loads(req.data)
        q, sent = body["query"], body["variables"].get("input", {})
        if "viewer" in q:
            return linear_reply(
                {
                    "viewer": {"id": "agent"},
                    "users": {
                        "nodes": [
                            {"id": f"u{n}", "admin": True, "app": False, "active": True}
                            for n in range(self.owners)
                        ]
                    },
                    "teams": {
                        "nodes": [
                            {
                                "id": "team",
                                "states": {
                                    "nodes": [
                                        {"id": s, "name": s} for s in linear.STATUSES
                                    ]
                                },
                            }
                        ]
                    },
                    "issueLabels": {"nodes": []},
                }
            )
        if "issues(" in q:
            nodes = [
                {
                    "id": c["id"],
                    "identifier": c["identifier"],
                    "title": c["title"],
                    "description": None,
                    "createdAt": c["created_at"],
                    "state": {"name": c["status"]},
                    "labels": {"nodes": []},
                    "attachments": {
                        "nodes": [
                            {
                                "id": c["attachments"][0],
                                "url": linear.github_url(c["link"]),
                            }
                        ]
                    },
                    "history": {
                        **(
                            {"pageInfo": {"hasNextPage": c["history_cut"]}}
                            if q.count("hasNextPage") > 1
                            else {}
                        ),
                        "nodes": [
                            {
                                "actor": {"id": ACTOR_IDS[h["actor"]]},
                                "fromState": {"name": h["from"]},
                                "toState": {"name": h["to"]},
                                "createdAt": h["at"],
                            }
                            for h in c["history"]
                        ],
                    },
                }
                for c in self.cards
            ]
            page = {"hasNextPage": False, "endCursor": None}
            return linear_reply({"issues": {"pageInfo": page, "nodes": nodes}})
        name = next(
            n
            for n in (
                "issueLabelCreate",
                "issueCreate",
                "issueUpdate",
                "attachmentDelete",
                "attachment",
            )
            if n in q
        )
        self.calls.append(name)
        self.inputs.append(sent)
        if name == "issueLabelCreate" and (self.labels_refused or "teamId" in sent):
            r = mock.MagicMock()
            r.__enter__.return_value.read.return_value = json.dumps(
                {"errors": [{"message": "not allowed to take action"}], "data": None}
            ).encode()
            return r
        if name == "attachment" and self.link_limited:
            raise rate_limited(req.full_url)
        self.n += 1
        return linear_reply(
            {
                "issueLabelCreate": {"issueLabel": {"id": f"l{self.n}"}},
                "issueCreate": {
                    "issue": {"id": f"i{self.n}", "identifier": f"JGA-{self.n}"}
                },
                "issueUpdate": {"success": True},
                "attachmentLinkURL": {"success": not self.link_fails},
                "attachmentDelete": {"success": True},
            }
        )


CREATE = {
    "op": "create",
    "link": {"repo": "o/r", "number": 9, "type": "issue"},
    "title": "t",
    "status": "Backlog",
    "labels": [],
}


def card_move(card, to):
    return {"op": "move", "card": card, "to": to, "add_labels": [], "remove_labels": []}


class LinearApplyTest(unittest.TestCase):
    def run_apply(self, fake, ops, **kw):
        with (
            mock.patch.object(linear, "_token", "t"),
            mock.patch("urllib.request.urlopen", side_effect=fake),
            mock.patch("time.sleep") as sleep,
        ):
            return linear.apply(ops, **kw), sleep

    def test_graphql_waits_out_a_rate_limit(self):
        with (
            mock.patch.object(linear, "_token", "t"),
            mock.patch(
                "urllib.request.urlopen",
                side_effect=[rate_limited(linear.API), linear_reply({"x": 1})],
            ),
            mock.patch("time.sleep") as sleep,
        ):
            self.assertEqual(linear.graphql("q"), {"x": 1})
        sleep.assert_called_once()

    def test_a_link_linear_refuses_stays_pending(self):
        link = {"op": "link", "card": "c", "link": CREATE["link"]}
        out, _ = self.run_apply(FakeLinear(link_fails=True), [link])
        self.assertEqual(out["applied"], [])
        self.assertEqual(out["pending"], [link])
        self.assertIn("attachmentLinkURL", out["error"])

    def test_a_lost_reply_leaves_the_op_pending_without_retrying_it(self):
        for failure in (
            TimeoutError("timed out"),
            urllib.error.HTTPError(
                linear.API, 502, "bad gateway", Message(), io.BytesIO(b"bad gateway")
            ),
        ):
            fake = FakeLinear()
            replies = iter([None, failure])

            def flaky(req, timeout=None, replies=replies, fake=fake):
                reply = next(replies, None)
                if reply is None:
                    return fake(req, timeout)
                raise reply

            out, _ = self.run_apply(flaky, [CREATE])
            self.assertEqual(fake.calls, [])
            self.assertEqual(len(out["pending"]), 1)
            self.assertIsNotNone(out["error"])

    def test_a_dropped_card_loses_its_links_before_it_is_closed(self):
        fake = FakeLinear()
        drop = {"op": "drop", "card": "c1", "attachments": ["a1"], "to": "Duplicate"}
        link = {"op": "link", "card": "c2", "link": CREATE["link"]}
        out, _ = self.run_apply(fake, [link, CREATE, drop])
        self.assertEqual(
            fake.calls,
            [
                "attachmentDelete",
                "issueUpdate",
                "issueCreate",
                "attachment",
                "attachment",
            ],
        )
        self.assertEqual(len(out["applied"]), 3)

    def test_moves_land_before_creates(self):
        fake = FakeLinear()
        out, _ = self.run_apply(fake, [CREATE, card_move("c1", "In Progress")])
        self.assertEqual(fake.calls, ["issueUpdate", "issueCreate", "attachment"])
        self.assertEqual([op.get("card") for op in out["applied"]], ["c1", "JGA-2"])
        self.assertEqual((out["pending"], out["error"]), ([], None))

    def test_a_lasting_rate_limit_leaves_the_rest_pending(self):
        fake = FakeLinear(link_limited=True)
        out, sleep = self.run_apply(fake, [CREATE, dict(CREATE, title="u")])
        self.assertEqual(out["applied"], [])
        self.assertEqual([op["title"] for op in out["pending"]], ["t", "u"])
        self.assertIn("429", out["error"])
        self.assertEqual(sleep.call_count, 2)

    NEW_LABEL_OPS = (
        dict(CREATE, labels=["repo: new"]),
        dict(card_move("c1", "Backlog"), add_labels=["repo: new"]),
    )

    def test_a_label_the_board_lacks_is_created_once_and_put_on_the_cards(self):
        fake = FakeLinear()
        out, _ = self.run_apply(fake, self.NEW_LABEL_OPS)
        self.assertEqual(
            fake.calls,
            [
                "issueLabelCreate",
                "issueLabelCreate",
                "issueUpdate",
                "issueCreate",
                "attachment",
            ],
        )
        self.assertEqual(
            fake.inputs[:2],
            [{"name": "repo", "isGroup": True}, {"name": "new", "parentId": "l1"}],
        )
        self.assertEqual(fake.inputs[2]["addedLabelIds"], ["l2"])
        self.assertEqual(fake.inputs[3]["labelIds"], ["l2"])
        self.assertEqual(len(out["applied"]), 2)
        self.assertEqual((out["error"], out["missing_labels"]), (None, {}))

    def test_a_label_linear_refuses_is_left_off_and_reported_with_the_reason(self):
        fake = FakeLinear(labels_refused=True)
        out, _ = self.run_apply(fake, self.NEW_LABEL_OPS)
        self.assertEqual(fake.calls.count("issueLabelCreate"), 1)
        self.assertEqual(len(out["applied"]), 2)
        self.assertEqual((out["pending"], out["error"]), ([], None))
        self.assertEqual(list(out["missing_labels"]), ["repo: new"])
        self.assertIn("not allowed", out["missing_labels"]["repo: new"])

    def test_spent_budget_defers_the_rest_without_error(self):
        fake = FakeLinear()
        out, _ = self.run_apply(fake, [card_move("c1", "Backlog"), CREATE], budget=-1)
        self.assertEqual(out["applied"], [])
        self.assertEqual(len(out["pending"]), 2)
        self.assertIsNone(out["error"])

    def test_cli_releases_only_claims_whose_card_moves_are_pending(self):
        fake = FakeLinear()
        decided = {
            "dispatch": [
                {"key": "o/r#1:triage", "card": "c1"},
                {"key": "o/r#2", "kind": "dependency"},
            ],
            "card_ops": [card_move("c1", "In Progress"), CREATE],
        }
        with tempfile.TemporaryDirectory() as d:
            plan_path = Path(d, "plan.json")
            plan_path.write_text(json.dumps(decided))
            with (
                mock.patch.object(linear, "_token", "t"),
                mock.patch.object(linear, "APPLY_BUDGET", -1),
                mock.patch("urllib.request.urlopen", side_effect=fake),
                mock.patch.object(sys, "argv", ["backlog.py", "apply", str(plan_path)]),
                mock.patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                backlog.main()
        self.assertEqual(json.loads(out.getvalue())["release"], ["o/r#1:triage"])

    def test_cli_keeps_a_claim_whose_card_is_already_in_progress(self):
        decided = {
            "dispatch": [{"key": "o/r#1:triage", "card": "c1"}],
            "card_ops": [
                dict(card_move("c1", "In Progress"), add_labels=["kind: backlog"])
            ],
        }
        with tempfile.TemporaryDirectory() as d:
            plan_path = Path(d, "plan.json")
            plan_path.write_text(json.dumps(decided))
            with (
                mock.patch.object(linear, "_token", "t"),
                mock.patch.object(linear, "APPLY_BUDGET", -1),
                mock.patch("urllib.request.urlopen", side_effect=FakeLinear()),
                mock.patch.object(sys, "argv", ["backlog.py", "apply", str(plan_path)]),
                mock.patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                backlog.main()
        self.assertEqual(json.loads(out.getvalue())["release"], [])

    def test_a_card_says_whether_its_history_was_read_in_full(self):
        cards = [card(1), {**card(2), "history_cut": True}]
        with (
            mock.patch.object(linear, "_token", "t"),
            mock.patch("urllib.request.urlopen", side_effect=FakeLinear(cards=cards)),
            mock.patch.object(sys, "argv", ["backlog.py", "board"]),
            mock.patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            backlog.main()
        self.assertEqual(
            [c["history_cut"] for c in json.loads(out.getvalue())["cards"]],
            [False, True],
        )


class GhRateLimitTest(unittest.TestCase):
    def test_gh_waits_out_a_rate_limit(self):
        limited = subprocess.CompletedProcess(
            [], 1, "", "HTTP 403: API rate limit exceeded"
        )
        ok = subprocess.CompletedProcess([], 0, "[]", "")
        with (
            mock.patch("subprocess.run", side_effect=[limited, ok]),
            mock.patch("time.sleep") as sleep,
        ):
            self.assertEqual(backlog.gh("api", "x"), [])
        sleep.assert_called_once()

    def test_gh_gives_up_on_other_client_errors(self):
        missing = subprocess.CompletedProcess([], 1, "", "HTTP 404: Not Found")
        with (
            mock.patch("subprocess.run", return_value=missing) as run,
            self.assertRaises(RuntimeError),
        ):
            backlog.gh("api", "x")
        self.assertEqual(run.call_count, 1)


ME = {"__typename": "User", "login": OWNER}
BOT = {"__typename": "Bot", "login": "reviewbot"}
AGENT = {"__typename": "Bot", "login": backlog.AGENT}
EVE = {"__typename": "User", "login": "eve"}
AGENT_BRANCH = "backlog-agent/o-r-1-build"
PR_READ = "-F number=12"
REPOS_READ = "nodes(ids:"
HISTORY_READ = "history("
REQUIRES_CI = [
    {
        "type": "required_status_checks",
        "parameters": {"required_status_checks": [{"context": "ci"}]},
    }
]


def fake_gh(replies):
    replies.setdefault("rules/branches", [])
    calls = []

    def answer(cmd, **_):
        line = " ".join(cmd)
        calls.append(
            " ".join(
                Path(a[6:]).read_text() if a.startswith("body=@") else a for a in cmd
            )
        )
        for needle, reply in replies.items():
            if needle in line:
                if isinstance(reply, list) and needle.startswith("-F number="):
                    reply = reply.pop(0) if len(reply) > 1 else reply[0]
                if isinstance(reply, BaseException):
                    raise reply
                if isinstance(reply, subprocess.CompletedProcess):
                    return reply
                out = reply if isinstance(reply, str) else json.dumps(reply)
                return subprocess.CompletedProcess(cmd, 0, out, "")
        raise AssertionError(f"unexpected gh call: {line[:80]}")

    return mock.patch("subprocess.run", side_effect=answer), calls


def said(author, at="2026-10-21T10:00:00Z", body="please rename this", edited=None):
    return {"author": author, "createdAt": at, "lastEditedAt": edited, "body": body}


def thread(*comments, resolved=False, more=False):
    page = {"pageInfo": {"hasNextPage": more}, "nodes": list(comments)}
    return {"isResolved": resolved, "comments": page}


def pull(comments=(), reviews=(), threads=(), more=(), **kw):
    node = {
        "state": "OPEN",
        "isDraft": False,
        "mergeStateStatus": "CLEAN",
        "headRefOid": "h1",
        "baseRefName": "main",
        "additions": 5,
        "deletions": 2,
        "changedFiles": 1,
        "mergeCommit": None,
        "labels": {"nodes": [{"name": "needs-review"}]},
        "commits": {"nodes": [{"commit": {"committedDate": "2026-10-21T09:00:00Z"}}]},
        "comments": {
            "pageInfo": {"hasPreviousPage": "comments" in more},
            "nodes": list(comments),
        },
        "reviews": {
            "pageInfo": {"hasPreviousPage": "reviews" in more},
            "nodes": list(reviews),
        },
        "reviewThreads": {"totalCount": len(threads), "nodes": list(threads)},
        **kw,
    }
    return {"data": {"repository": {"pullRequest": node}}}


def detail(*pulls, files=({"filename": "a.py"},), **replies):
    patched, calls = fake_gh(
        {PR_READ: list(pulls), "pulls/12/files": list(files), **replies}
    )
    with patched, mock.patch("time.sleep") as sleep:
        return backlog.pr_detail("o/r", 12, OWNER), calls, sleep


def review_of(*pulls, **replies):
    return detail(*pulls, **replies)[0]["review"]


class PullRequestReadTest(unittest.TestCase):
    def test_a_read_gives_the_state_the_size_and_the_required_checks_of_the_head(self):
        checks = {
            "rules/branches/main": REQUIRES_CI,
            "commits/h1/check-runs": [
                {
                    "check_runs": [
                        {
                            "name": "ci",
                            "status": "completed",
                            "conclusion": "success",
                            "started_at": "2026-10-21T09:05:00Z",
                        }
                    ]
                }
            ],
            "commits/h1/status": {"statuses": []},
        }
        self.assertEqual(
            detail(pull(), **checks)[0],
            {
                "state": "OPEN",
                "head": "h1",
                "base": "main",
                "draft": False,
                "merge_state": "CLEAN",
                "labels": ["needs-review"],
                "review": {
                    "checks": "green",
                    "pushed_at": "2026-10-21T09:00:00Z",
                    "files": ["a.py"],
                    "changed_files": 1,
                    "lines": 7,
                    "unresolved": 0,
                    "feedback_at": None,
                    "owner_feedback_at": None,
                },
            },
        )

    def test_a_base_branch_that_requires_no_checks_gives_no_check_state(self):
        got, calls, _ = detail(pull())
        self.assertIsNone(got["review"]["checks"])
        self.assertFalse([c for c in calls if "check-runs" in c])

    def test_a_renamed_file_is_listed_under_both_names(self):
        files = [
            {"filename": "docs/new.md", "previous_filename": ".github/old.yml"},
            {"filename": "a.py"},
        ]
        self.assertEqual(
            review_of(pull(), files=files)["files"],
            ["docs/new.md", ".github/old.yml", "a.py"],
        )

    def test_only_the_owner_and_a_bot_opening_a_thread_give_feedback(self):
        at = "2026-10-21T10:00:00Z"
        marked = "\n <!-- backlog-agent -->\nfixed"
        cases = {
            "the owner's comment": (pull(comments=[said(ME)]), at),
            "the owner's review body": (pull(reviews=[said(ME)]), at),
            "the owner's reply in a thread": (
                pull(threads=[thread(said(EVE, "2026-10-21T08:00:00Z"), said(ME))]),
                at,
            ),
            "a bot opening a thread": (pull(threads=[thread(said(BOT))]), at),
            "a bot's comment": (pull(comments=[said(BOT)]), None),
            "a bot's review body": (pull(reviews=[said(BOT)]), None),
            "a bot's reply in a thread": (
                pull(threads=[thread(said(EVE), said(BOT))]),
                None,
            ),
            "a stranger's comment": (pull(comments=[said(EVE)]), None),
            "a stranger's review body": (pull(reviews=[said(EVE)]), None),
            "a stranger's thread": (pull(threads=[thread(said(EVE))]), None),
            "a deleted account's comment": (pull(comments=[said(None)]), None),
            "a comment by a bot named like the owner": (
                pull(comments=[said({"__typename": "Bot", "login": OWNER})]),
                None,
            ),
            "the agent's comment": (pull(comments=[said(ME, body=marked)]), None),
            "the agent's thread reply": (
                pull(threads=[thread(said(EVE), said(ME, body=marked))]),
                None,
            ),
            "a bot's thread that starts with the marker": (
                pull(threads=[thread(said(BOT, body=marked))]),
                None,
            ),
            "the agent's own thread without the marker": (
                pull(threads=[thread(said(AGENT))]),
                None,
            ),
            "the empty review a thread reply leaves": (
                pull(reviews=[said(ME, body="")]),
                None,
            ),
            "a review the owner has not submitted": (
                pull(reviews=[said(ME, at=None)]),
                None,
            ),
        }
        for name, (node, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(review_of(node)["feedback_at"], expected)

    def test_the_owners_newest_feedback_is_timed_apart_from_a_bots(self):
        got = review_of(
            pull(
                comments=[
                    said(ME, "2026-10-21T09:00:00Z"),
                    said(ME, "2026-10-21T08:00:00Z"),
                ],
                threads=[thread(said(BOT, "2026-10-21T11:00:00Z"))],
            )
        )
        self.assertEqual(
            (got["feedback_at"], got["owner_feedback_at"]),
            ("2026-10-21T11:00:00Z", "2026-10-21T09:00:00Z"),
        )
        self.assertIsNone(
            review_of(pull(threads=[thread(said(BOT))]))["owner_feedback_at"]
        )

    def test_the_owners_edit_counts_as_new_feedback_and_a_bots_does_not(self):
        edited = "2026-10-21T15:00:00Z"
        got = review_of(
            pull(
                comments=[said(ME, "2026-10-21T09:00:00Z", edited=edited)],
                threads=[thread(said(BOT, "2026-10-21T11:00:00Z", edited=edited))],
            )
        )
        self.assertEqual(
            (got["feedback_at"], got["owner_feedback_at"]), (edited, edited)
        )
        got = review_of(
            pull(threads=[thread(said(BOT, "2026-10-21T11:00:00Z", edited=edited))])
        )
        self.assertEqual(got["feedback_at"], "2026-10-21T11:00:00Z")

    def test_the_required_checks_are_those_of_the_base_branch(self):
        green = {
            "commits/h1/check-runs": [
                {
                    "check_runs": [
                        {
                            "name": "ci",
                            "status": "completed",
                            "conclusion": "success",
                            "started_at": "2026-10-21T09:05:00Z",
                        }
                    ]
                }
            ],
            "commits/h1/status": {"statuses": []},
        }
        node = pull(baseRefName="release")
        on_main = {"rules/branches/main": REQUIRES_CI, **green}
        on_release = {"rules/branches/release": REQUIRES_CI, **green}
        self.assertIsNone(review_of(node, **on_main)["checks"])
        self.assertEqual(review_of(node, **on_release)["checks"], "green")

    def test_an_unresolved_thread_counts_when_feedback_opened_it(self):
        marked = "<!-- backlog-agent -->\nwhy"
        got = review_of(
            pull(
                threads=[
                    thread(said(ME)),
                    thread(said(BOT), said(ME, body=marked)),
                    thread(said(BOT), resolved=True),
                    thread(said(EVE), said(ME)),
                    thread(said(ME, body=marked)),
                ]
            )
        )
        self.assertEqual(got["unresolved"], 2)

    def test_a_thread_past_the_page_read_counts_as_unresolved(self):
        threads = {"totalCount": 101, "nodes": [thread(said(BOT), resolved=True)]}
        self.assertEqual(review_of(pull(reviewThreads=threads))["unresolved"], 100)

    def test_a_merge_state_github_is_still_computing_is_read_once_more(self):
        unknown = pull(mergeStateStatus="UNKNOWN")
        got, calls, sleep = detail(unknown, pull())
        self.assertEqual(got["merge_state"], "CLEAN")
        sleep.assert_called_once()

        got, calls, sleep = detail(unknown, unknown, pull())
        self.assertEqual(got["merge_state"], "UNKNOWN")
        self.assertEqual(len([c for c in calls if PR_READ in c]), 2)

        merged = pull(state="MERGED", mergeStateStatus="UNKNOWN")
        self.assertEqual(len([c for c in detail(merged)[1] if PR_READ in c]), 1)


def pr_node(
    number=12, author=backlog.AGENT, branch=AGENT_BRANCH, fork=False, closes=(1,)
):
    return {
        "number": number,
        "title": f"PR {number}",
        "body": "",
        "createdAt": "2026-10-01T00:00:00Z",
        "isDraft": False,
        "mergeable": "MERGEABLE",
        "headRefOid": "h0",
        "headRefName": branch,
        "isCrossRepository": fork,
        "author": {"login": author},
        "labels": {"nodes": []},
        "files": {"nodes": [{"path": "uv.lock"}]},
        "closingIssuesReferences": {
            "nodes": [
                {"number": n, "repository": {"nameWithOwner": "o/r"}} for n in closes
            ]
        },
        "autoMergeRequest": None,
    }


def repo_node(name="o/r", topics=(), prs=(), issues=(), more_prs=0):
    return {
        "nameWithOwner": name,
        "isFork": False,
        "owner": {"login": name.split("/")[0]},
        "repositoryTopics": {"nodes": [{"topic": {"name": t}} for t in topics]},
        "defaultBranchRef": {
            "name": "main",
            "target": {"oid": "m1", "committedDate": "2026-10-20T00:00:00Z"},
        },
        "pullRequests": {"totalCount": more_prs + len(prs), "nodes": list(prs)},
        "issues": {"nodes": list(issues)},
        "vulnerabilityAlerts": {"nodes": []},
    }


def installed(*repos, archived=()):
    listed = [
        {
            "node_id": r["nameWithOwner"],
            "owner": {"login": r["owner"]["login"]},
            "archived": r in archived,
        }
        for r in [*repos, *archived]
    ]
    return {
        backlog.REPOS: [{"repositories": listed}],
        REPOS_READ: {"data": {"nodes": list(repos)}},
    }


def commit(message, branch=None):
    prs = [{"headRefName": branch}] if branch else []
    return {"message": message, "associatedPullRequests": {"nodes": prs}}


def history(*commits):
    target = {"history": {"nodes": list(commits)}}
    return [{"data": {"repository": {"defaultBranchRef": {"target": target}}}}]


def landing(pr, sha, at="2026-10-20T12:00:00+00:00", repo="o/r"):
    return {"repo": repo, "pr": pr, "head": f"h{pr}", "sha": sha, "at": at}


def collected(replies, *args):
    patched, calls = fake_gh(replies)
    with patched:
        return backlog.collect(*args), calls


class CollectTest(unittest.TestCase):
    def test_the_agents_issue_linked_pull_request_on_an_agent_branch_is_read_in_full(
        self,
    ):
        replies = {
            **installed(repo_node(prs=[pr_node()])),
            PR_READ: [pull(labels={"nodes": [{"name": "agent:hold"}]})],
            "pulls/12/files": [{"filename": "a.py"}],
        }
        snapshot, _ = collected(replies)
        self.assertEqual(
            snapshot["repos"][0]["other_prs"],
            [
                {
                    "number": 12,
                    "title": "PR 12",
                    "author": backlog.AGENT,
                    "draft": False,
                    "created_at": "2026-10-01T00:00:00Z",
                    "labels": ["agent:hold"],
                    "linked_issues": [1],
                    "linked_refs": [],
                    "head": "h1",
                    "base": "main",
                    "state": "OPEN",
                    "merge_state": "CLEAN",
                    "review": {
                        "checks": None,
                        "pushed_at": "2026-10-21T09:00:00Z",
                        "files": ["a.py"],
                        "changed_files": 1,
                        "lines": 7,
                        "unresolved": 0,
                        "feedback_at": None,
                        "owner_feedback_at": None,
                    },
                }
            ],
        )

    def test_a_list_of_open_pull_requests_cut_short_is_marked(self):
        for more, cut in ((0, False), (1, True)):
            with self.subTest(more):
                snapshot, _ = collected({**installed(repo_node(more_prs=more))})
                self.assertIs(snapshot["repos"][0]["prs_cut"], cut)

    def test_an_agent_pull_request_that_cannot_be_read_keeps_its_place_and_cannot_land(
        self,
    ):
        for unread in (gh_error("HTTP 502: Bad Gateway"), "not json"):
            replies = {**installed(repo_node(prs=[pr_node()])), PR_READ: unread}
            with mock.patch("sys.stderr", io.StringIO()) as err:
                snapshot, _ = collected(replies)
            (pr,) = snapshot["repos"][0]["other_prs"]
            self.assertEqual(pr["review"], {})
            self.assertIn("o/r#12 not read", err.getvalue())
        L = cleared()
        L["tasks"][REVIEW]["head"] = pr["head"]
        result = plan({**landable(), "repos": snapshot["repos"]}, L, DUE)
        self.assertNotIn(REVIEW, keys(result))
        self.assertEqual((lands(result), why(result)), ([], [(12, "not open")]))
        self.assertEqual(L["tasks"][REVIEW]["status"], "land")

    def test_a_pull_request_read_onto_another_branch_than_the_default_cannot_land(
        self,
    ):
        for base, expected in [
            ("release", "base not the default branch"),
            ("main", "issue not the owner's"),
        ]:
            with self.subTest(base):
                replies = {
                    **installed(repo_node(prs=[pr_node()])),
                    PR_READ: [pull(headRefOid=HEAD, baseRefName=base)],
                    "pulls/12/files": [],
                }
                snapshot, _ = collected(replies)
                result = plan(
                    {**landable(), "repos": snapshot["repos"]}, cleared(), DUE
                )
                self.assertEqual(why(result), [(12, expected)])

    def test_any_other_pull_request_gets_its_head_and_no_review(self):
        others = {
            "someone else's": pr_node(author="eve"),
            "the owner's": pr_node(author=OWNER),
            "from a fork": pr_node(fork=True),
            "on the owner's own branch": pr_node(branch="fix/typo"),
            "on a branch that only starts like the agent's": pr_node(
                branch=AGENT_BRANCH + "-2"
            ),
            "on a dependency-work branch for a package named build": pr_node(
                branch="backlog-agent/o-r-dep-pip-build"
            ),
            "without an issue": pr_node(closes=()),
        }
        for name, node in others.items():
            with self.subTest(name):
                snapshot, _ = collected({**installed(repo_node(prs=[node]))})
                (got,) = snapshot["repos"][0]["other_prs"]
                self.assertEqual((got["head"], "review" in got), ("h0", False))

    def test_a_pull_request_that_only_mentions_an_issue_of_another_repo_is_the_agents(
        self,
    ):
        node = {**pr_node(closes=()), "body": "Part of o/other#3"}
        replies = {
            **installed(repo_node(prs=[node])),
            PR_READ: [pull()],
            "pulls/12/files": [],
        }
        (got,) = collected(replies)[0]["repos"][0]["other_prs"]
        self.assertIn("review", got)

    def test_a_repo_lands_only_with_the_topic_and_never_the_agents_own_repos(self):
        topics = ["backlog-agent-land"]
        replies = {
            **installed(
                repo_node("jakob1379/x", topics),
                repo_node("jakob1379/y", ["backlog-agent"]),
                repo_node("jakob1379/backlog-agent", topics),
                repo_node("jakob1379/nix-config", topics),
                repo_node("jakob1379/converge-review", topics),
            )
        }
        snapshot, _ = collected(replies)
        self.assertEqual(
            {r["repo"].split("/")[1]: r["land"] for r in snapshot["repos"]},
            {
                "x": True,
                "y": False,
                "backlog-agent": False,
                "nix-config": False,
                "converge-review": False,
            },
        )

    def test_a_repo_gets_the_add_ci_task_only_with_the_topic(self):
        replies = installed(
            repo_node("o/x", ["backlog-agent-add-ci"]),
            repo_node("o/y", ["backlog-agent-land"]),
        )
        snapshot, _ = collected(replies)
        self.assertEqual(
            {r["repo"]: r["add_ci"] for r in snapshot["repos"]},
            {"o/x": True, "o/y": False},
        )

    def test_a_landing_is_reverted_by_a_revert_commit_or_a_revert_pull_request(self):
        landed = [
            landing(12, "abc123"),
            landing(14, "def456", at="2026-10-19T12:00:00+00:00"),
            landing(15, "fed789"),
            landing(16, "aaa111", repo="o/elsewhere"),
        ]
        replies = {
            **installed(repo_node()),
            "since=2026-10-19T12:00:00+00:00": history(
                commit('Revert "fix"\n\nThis reverts commit abc123.'),
                commit('Revert "feat" (#20)', "revert-14-backlog-agent/o-r-2-build"),
                commit("Mentions fed789 and aaa111", "revert-150-x"),
                commit("feat: more"),
            ),
        }
        snapshot, calls = collected(replies, landed)
        self.assertEqual(snapshot["repos"][0]["reverted"], [12, 14])
        self.assertEqual(len([c for c in calls if HISTORY_READ in c]), 1)

    def test_a_revert_past_the_first_hundred_commits_still_pauses(self):
        replies = {
            **installed(repo_node()),
            HISTORY_READ: history(*[commit("feat: n")] * 100)
            + history(commit("This reverts commit abc123.")),
        }
        snapshot, calls = collected(replies, [landing(12, "abc123")])
        self.assertEqual(snapshot["repos"][0]["reverted"], [12])
        (read,) = [c for c in calls if HISTORY_READ in c]
        self.assertIn("--paginate --slurp", read)

    def test_a_landing_not_read_back_is_still_reverted_by_a_revert_commit(self):
        cases = {
            "the merge commit is read": ({"oid": "m9"}, "m9", [12]),
            "no merge commit to read": (None, "None", []),
        }
        for name, (merge_commit, reverts, expected) in cases.items():
            with self.subTest(name):
                replies = {
                    **installed(repo_node()),
                    PR_READ: [pull(state="MERGED", mergeCommit=merge_commit)],
                    HISTORY_READ: history(
                        commit(f'Revert "fix (#12)"\n\nThis reverts commit {reverts}.')
                    ),
                }
                snapshot, _ = collected(replies, [landing(12, None)])
                self.assertEqual(snapshot["repos"][0]["reverted"], expected)

    def test_a_landing_already_reverted_is_not_looked_for_again(self):
        old = landing(12, "abc123", at="2026-09-01T12:00:00+00:00")
        replies = {
            **installed(repo_node()),
            HISTORY_READ: history(commit("This reverts commit abc123.")),
        }
        for name, paused in [("still paused", True), ("pause lifted", False)]:
            with self.subTest(name):
                landed = [{**old, "reverted": paused}, landing(14, "def456")]
                snapshot, calls = collected(replies, landed)
                self.assertEqual(snapshot["repos"][0]["reverted"], [])
                (read,) = [c for c in calls if HISTORY_READ in c]
                self.assertIn("since=2026-10-20T12:00:00+00:00", read)

    def test_threads_that_left_the_open_lists_are_read_for_how_they_ended(self):
        def reply(**found):
            found = {"closed": True, "closedAt": "2026-10-21T11:00:00Z", **found}
            return {"data": {"repository": {"issueOrPullRequest": found}}}

        def closed_by(closer):
            return {"timelineItems": {"nodes": [{"closer": closer}]}}

        merged = {"url": "https://github.com/o/r/pull/12", "mergeCommit": {"oid": "m9"}}
        end = {"at": "2026-10-21T11:00:00Z", "reason": None, "pr": None, "sha": None}
        by_pr = {"pr": merged["url"], "sha": "m9"}
        gone = "gh: Could not resolve to an issue or pull request with the number of 5."
        cases = {
            "merged": (reply(**merged), {**end, **by_pr}),
            "closed unmerged": (
                reply(url=merged["url"], mergeCommit=None),
                {**end, "pr": merged["url"]},
            ),
            "issue closed by a pull request": (
                reply(stateReason="COMPLETED", **closed_by(merged)),
                {**end, **by_pr, "reason": "COMPLETED"},
            ),
            "issue closed by hand": (
                reply(stateReason="NOT_PLANNED", **closed_by(None)),
                {**end, "reason": "NOT_PLANNED"},
            ),
            "issue closed by a bare commit": (
                reply(stateReason="COMPLETED", **closed_by({})),
                {**end, "reason": "COMPLETED"},
            ),
            "still open past the first page": (reply(closed=False), None),
            "deleted": (gh_error(gone), {**end, "at": "1970-01-01T00:00:00+00:00"}),
            "unreadable": (gh_error("HTTP 502"), None),
        }
        for name, (found, expected) in cases.items():
            with self.subTest(name), mock.patch("sys.stderr", io.StringIO()):
                snapshot, _ = collected(
                    {"closedAt": found, **installed(repo_node())}, (), {"o/r#5": {}}
                )
                self.assertEqual(snapshot["ended"].get("o/r#5"), expected)

    def test_only_threads_that_can_have_a_new_ending_are_read(self):
        long_ago = {"at": "2026-01-01T00:00:00Z", "sha": None, "reason": None}
        merged = {"at": datetime.now(UTC).isoformat(), "sha": "m9", "reason": None}
        threads = {
            "o/r#12": {},
            "o/r#5": {"ended": merged},
            "o/r#6": {"ended": long_ago},
            "o/gone#1": {},
        }
        replies = installed(repo_node(prs=[pr_node(branch="x")]))
        _, calls = collected(replies, (), threads)
        self.assertEqual([c for c in calls if "closedAt" in c], [])

        yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        threads["o/r#6"] = {"ended": {**long_ago, "at": yesterday}}
        threads["o/r#7"] = {"ended": {**merged, "reason": "COMPLETED"}}
        still = {"data": {"repository": {"issueOrPullRequest": {"closed": False}}}}
        _, calls = collected({"closedAt": still, **replies}, (), threads)
        read = [c.rsplit("number=", 1)[1] for c in calls if "closedAt" in c]
        self.assertEqual(read, ["6", "7"])

    def test_collect_reads_the_installations_unarchived_repos_and_its_owner(self):
        replies = installed(repo_node("o/x"), archived=[repo_node("o/old")])
        snapshot, calls = collected(replies)
        self.assertEqual(
            (snapshot["owner"], [r["repo"] for r in snapshot["repos"]]),
            ("o", ["o/x"]),
        )
        (read,) = [c for c in calls if REPOS_READ in c]
        self.assertNotIn("o/old", read)

    def test_a_repo_without_a_landing_costs_no_history_read(self):
        replies = {**installed(repo_node("o/r"), repo_node("o/quiet"))}
        for args in ((), ([landing(16, "aaa111", repo="o/elsewhere")],)):
            snapshot, calls = collected(replies, *args)
            self.assertEqual([r["reverted"] for r in snapshot["repos"]], [[], []])
            self.assertFalse([c for c in calls if HISTORY_READ in c])

    def test_the_collect_command_reads_the_landings_from_the_ledger(self):
        replies = {
            **installed(repo_node()),
            HISTORY_READ: history(commit("This reverts commit abc123.")),
        }
        patched, _ = fake_gh(replies)
        with tempfile.TemporaryDirectory() as d:
            ledger = Path(d, "ledger.json")
            ledger.write_text(
                json.dumps({**empty(), "landed": [landing(12, "abc123")]})
            )
            with (
                patched,
                mock.patch.object(backlog, "LEDGER", ledger),
                mock.patch.object(linear, "CLIENT", Path(d, "no-client")),
                mock.patch.object(sys, "argv", ["backlog.py", "collect"]),
                mock.patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                backlog.main()
        self.assertEqual(json.loads(out.getvalue())["repos"][0]["reverted"], [12])

    def test_a_strangers_marker_comment_does_not_hide_the_owners_reply(self):
        marked = "\n <!-- backlog-agent -->\nhi"
        node = {
            "number": 1,
            "title": "t",
            "body": "",
            "createdAt": "2026-10-01T00:00:00Z",
            "author": {"login": OWNER},
            "labels": {"nodes": []},
            "comments": {
                "nodes": [
                    said(ME, "2026-10-21T10:00:00Z", marked),
                    said(ME, "2026-10-21T11:00:00Z", "like this"),
                    said(EVE, "2026-10-21T11:30:00Z", marked),
                ]
            },
        }
        snapshot, _ = collected({**installed(repo_node(issues=[node]))})
        info = card(
            1,
            "Needs info",
            [moved("In Progress", "Needs info", "agent", "2026-10-21T10:00:00Z")],
            labels=["needs-repro"],
        )
        snapshot["board"] = {"statuses": [], "cards": [info]}
        self.assertEqual(
            plan(snapshot, empty(), NOW)["card_ops"][:1],
            [mv(1, "Needs triage", remove=["needs-repro"])],
        )

    def test_an_issue_comment_starting_with_the_marker_after_whitespace_is_the_agents(
        self,
    ):
        def by_agent(body):
            node = {
                "number": 1,
                "title": "t",
                "body": "",
                "createdAt": "2026-10-01T00:00:00Z",
                "author": {"login": OWNER},
                "labels": {"nodes": []},
                "comments": {
                    "nodes": [
                        {
                            "author": {"login": OWNER},
                            "createdAt": "2026-10-02T00:00:00Z",
                            "body": body,
                        }
                    ]
                },
            }
            return backlog.issue_record(node, OWNER)["comments"][0]["by_agent"]

        self.assertTrue(by_agent("<!-- backlog-agent -->\nx"))
        self.assertTrue(by_agent("\n <!-- backlog-agent -->\nx"))
        self.assertFalse(by_agent("see <!-- backlog-agent -->"))


MAIN_CHECKS = "commits/main/check-runs"
REPO_READ = "repos/o/r"


def check_runs(status="completed", conclusion="success"):
    run = {"name": "ci", "status": status, "conclusion": conclusion}
    return [{"check_runs": [{**run, "started_at": "2026-10-21T09:05:00Z"}]}]


GREEN_CHECKS = {
    "rules/branches": REQUIRES_CI,
    MAIN_CHECKS: check_runs(),
    "check-runs": check_runs(),
    "/status": {"statuses": []},
    "/files": [{"filename": "a.py"}],
    REPO_READ: {"topics": [backlog.LAND_TOPIC], "default_branch": "main"},
}
STILL_OPEN = pull(headRefOid=HEAD)
NOW_MERGED = pull(headRefOid=HEAD, state="MERGED", mergeCommit={"oid": "m9"})
MERGE = "pr merge"


def gh_error(text):
    return subprocess.CompletedProcess([], 1, "", text)


def clock(at):
    times = list(at) if isinstance(at, list) else [at]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            at = times.pop(0) if len(times) > 1 else times[0]
            return at or datetime.now(tz)

    return Clock


REFUSED = "issue not the owner's"


class LandCommandTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)

    def land(self, L, replies, c=None, decided=None, tracker=None, now=None):
        c = c or landable()
        tracker = tracker or FakeLinear(cards=c.get("board", {}).get("cards", []))
        decided = decided or plan(c, L, DUE)
        paths = [self.dir / n for n in ("ledger.json", "c.json", "plan.json")]
        for path, content in zip(paths, (L, c, decided)):
            path.write_text(json.dumps(content))
        patched, self.calls = fake_gh(
            {"/comments": {"id": 7}, **GREEN_CHECKS, **replies}
        )
        self.out = io.StringIO()
        with (
            patched,
            mock.patch("time.sleep"),
            mock.patch.object(linear, "_token", "t"),
            mock.patch("urllib.request.urlopen", side_effect=tracker),
            mock.patch.object(backlog, "LEDGER", paths[0]),
            mock.patch.object(backlog, "datetime", clock(now)),
            mock.patch.object(
                sys, "argv", ["backlog.py", "land", *map(str, paths[1:])]
            ),
            mock.patch("sys.stdout", self.out),
        ):
            backlog.main()
        return json.loads(self.out.getvalue())

    def ledger(self):
        return json.loads((self.dir / "ledger.json").read_text())

    def merges(self):
        return [c for c in self.calls if MERGE in c]

    def outcome(self, out):
        merged = [int(c.split()[3]) for c in self.merges()]
        self.assertEqual(merged, [t["pr"] for t in out["landed"]])
        return merged, [t["why"] for t in out["refused"]]

    def test_a_landed_pull_request_says_so_in_its_status_comment_right_away(self):
        L = cleared()
        runs = [status_run("review", "land", key=REVIEW)]
        L["threads"] = {"o/r#12": {"comment": 7, "runs": runs, "report": None}}
        self.land(
            L, {PR_READ: [STILL_OPEN, NOW_MERGED], MERGE: "", "comments/7": {"id": 7}}
        )
        (edited,) = [c for c in self.calls if "PATCH repos/o/r/issues/comments/7" in c]
        self.assertIn(
            "**All review findings were answered. Landed as"
            " [`m9`](https://github.com/o/r/commit/m9).**",
            edited,
        )
        self.assertIn("rivet-happy.svg", edited)

    def test_a_merge_that_succeeds_is_recorded_with_its_merge_commit(self):
        out = self.land(cleared(), {PR_READ: [STILL_OPEN, NOW_MERGED], MERGE: ""})
        self.assertEqual(
            out, {"landed": [{"repo": "o/r", "pr": 12, "sha": "m9"}], "refused": []}
        )
        self.assertEqual(
            self.merges(),
            [f"gh pr merge 12 --repo o/r --squash --match-head-commit {HEAD}"],
        )
        (entry,) = self.ledger()["landed"]
        self.assertEqual(
            without(entry, "at"),
            {"repo": "o/r", "pr": 12, "head": HEAD, "sha": "m9", "finding": False},
        )
        self.assertLess(
            datetime.now(UTC) - datetime.fromisoformat(entry["at"]),
            timedelta(minutes=1),
        )

    def test_a_landing_is_marked_when_it_closes_a_finding(self):
        acted = OWNER_ACTS["asked for the triage"]
        far = landable(
            agent_pr(linked_refs=["o/x#5"]),
            cards=[card(1, "In Review"), card(5, "In Review", acted, repo="o/x")],
        )
        far["repos"].append(backlog_repo(found(5), name="o/x"))
        one_of_two = landable(
            agent_pr(issues=[1, 2]),
            cards=[card(1, "In Review"), card(2, "In Review", acted)],
        )
        one_of_two["repos"][0]["issues"] = [issue(1), found(2)]
        cases = {
            "a finding the scan marked": (*finding(acted), True),
            "a finding the ledger remembers": (*finding(acted, remembered=True), True),
            "a finding only named from another repo": (far, cleared(), False),
            "one of two linked issues": (one_of_two, cleared(), True),
            "issues the owner wrote": (
                landable(agent_pr(issues=[1, 2])),
                cleared(),
                False,
            ),
        }
        for name, (c, L, expected) in cases.items():
            with self.subTest(name):
                out = self.land(L, {PR_READ: [STILL_OPEN, NOW_MERGED], MERGE: ""}, c)
                self.assertEqual(out["refused"], [])
                (entry,) = self.ledger()["landed"]
                self.assertIs(entry["finding"], expected)

    def test_a_finding_needs_the_owners_act_in_the_fresh_history_of_its_card(self):
        acted = OWNER_ACTS["approved the plan"]
        undone = NO_OWNER_ACT[
            "an old approval, then the agent's triage and another user's move"
        ]
        for name, fresh, expected in [
            ("the act is still there", acted, ([12], [])),
            ("the act is gone", AGENT_ONLY, ([], [REFUSED])),
            ("another user moved it last", undone, ([], [REFUSED])),
        ]:
            with self.subTest(name):
                c, L = finding(acted)
                tracker = FakeLinear(cards=[card(1, "In Review", fresh)])
                replies = {PR_READ: [STILL_OPEN, NOW_MERGED], MERGE: ""}
                out = self.land(L, replies, c, tracker=tracker)
                self.assertEqual(self.outcome(out), expected)

    def test_a_finding_fixed_on_an_earned_record_is_refused_once_the_record_is_lost(
        self,
    ):
        edge = (DUE - backlog.LAND_RECORD).isoformat()
        revert = {HISTORY_READ: history(commit("This reverts commit s9."))}
        here = {**landing(9, "s9"), "finding": True}
        aged = earned(1, at=edge)
        for name, last, replies, now, expected in [
            ("the record holds", earned(1), {}, DUE, ([12], [])),
            ("no revert is found", [here], {HISTORY_READ: history()}, DUE, ([12], [])),
            ("a finding landing was reverted", [here], revert, DUE, ([], [REFUSED])),
            ("a landing aged out", aged, {}, DUE + timedelta(hours=1), ([], [REFUSED])),
        ]:
            with self.subTest(name):
                c, L = finding(AGENT_ONLY)
                L["origins"], L["landed"] = {"o/r#1": "finding"}, [*earned(4), *last]
                merged = {PR_READ: [STILL_OPEN, NOW_MERGED], MERGE: ""}
                replies = {**merged, HISTORY_READ: history(), **replies}
                out = self.land(L, replies, c, now=now)
                self.assertEqual(self.outcome(out), expected)

    def test_a_finding_landing_reverted_in_another_repo_after_the_plan_loses_the_record(
        self,
    ):
        lifted = snap(elsewhere(land=False))
        for name, reply, expected, record in [
            ("no revert is found", history(), ([12], []), 6),
            (
                "a finding landing was reverted",
                history(commit("This reverts commit s0.")),
                ([], [REFUSED]),
                0,
            ),
            (
                "the history cannot be read",
                gh_error("HTTP 502"),
                ([], ["gh api graphql: HTTP 502"]),
                5,
            ),
        ]:
            with self.subTest(name):
                c, L = finding(AGENT_ONLY)
                L["origins"], L["landed"] = {"o/r#1": "finding"}, earned()
                replies = {PR_READ: [STILL_OPEN, NOW_MERGED], MERGE: ""}
                out = self.land(L, {**replies, HISTORY_READ: reply}, c, now=DUE)
                self.assertEqual(self.outcome(out), expected)
                after = plan(lifted, self.ledger(), DUE)["findings"]["record"]
                self.assertEqual(after, record)
                since = self.ledger().get("findings_since")
                self.assertEqual(since, DUE.isoformat() if record == 0 else None)

    def test_any_landing_reverted_after_the_plan_loses_the_record(self):
        c, L = finding(AGENT_ONLY)
        L["origins"] = {"o/r#1": "finding"}
        L["landed"] = [*earned(), landing(9, "s9", repo="o/third")]
        replies = {
            PR_READ: [STILL_OPEN, NOW_MERGED],
            MERGE: "",
            HISTORY_READ: history(commit("This reverts commit s9.")),
        }
        out = self.land(L, replies, c, now=DUE)
        self.assertEqual(self.outcome(out), ([], [REFUSED]))
        self.assertEqual(self.ledger()["findings_since"], DUE.isoformat())

    def test_a_pull_request_not_fixed_on_the_record_reads_no_other_repos_history(self):
        acted = OWNER_ACTS["asked for the triage"]
        for name, (c, L), origin in [
            ("an issue the owner wrote", (landable(), cleared()), "topup"),
            ("a finding the owner acted on", finding(acted), "owner"),
        ]:
            with self.subTest(name):
                L["origins"], L["landed"] = {"o/r#1": origin}, earned()
                out = self.land(L, {PR_READ: [STILL_OPEN, NOW_MERGED], MERGE: ""}, c)
                self.assertEqual(self.outcome(out), ([12], []))
                self.assertEqual([c for c in self.calls if HISTORY_READ in c], [])

    def test_what_changed_after_the_plan_is_refused_and_nothing_is_merged(self):
        cases = {
            "the head moved": (pull(headRefOid="b" * 40), "verdict is stale"),
            "the owner closed it": (pull(headRefOid=HEAD, state="CLOSED"), "not open"),
            "the base changed": (
                pull(headRefOid=HEAD, baseRefName="release"),
                "base not the default branch",
            ),
            "the owner held it": (
                pull(headRefOid=HEAD, labels={"nodes": [{"name": "agent:hold"}]}),
                "held by the owner",
            ),
            "a check went red": (
                pull(headRefOid=HEAD, mergeStateStatus="UNSTABLE"),
                "merge state unstable",
            ),
            "the owner opened a thread": (
                pull(headRefOid=HEAD, threads=[thread(said(ME))]),
                "open feedback",
            ),
            "more comments than the read holds": (
                pull(headRefOid=HEAD, more=["comments"]),
                "open feedback",
            ),
            "more reviews than the read holds": (
                pull(headRefOid=HEAD, more=["reviews"]),
                "open feedback",
            ),
            "a thread longer than the read": (
                pull(
                    headRefOid=HEAD,
                    threads=[thread(said(BOT), resolved=True, more=True)],
                ),
                "open feedback",
            ),
        }
        for name, (fresh, expected) in cases.items():
            with self.subTest(name):
                out = self.land(cleared(), {PR_READ: [fresh]})
                self.assertEqual(
                    out,
                    {
                        "landed": [],
                        "refused": [{"repo": "o/r", "pr": 12, "why": expected}],
                    },
                )
                self.assertEqual(self.merges(), [])
                self.assertEqual(self.ledger().get("landed", []), [])
                self.assertEqual(lands(plan(landable(), self.ledger(), DUE)), [12])

    def test_what_changed_outside_the_pull_request_after_the_plan_is_refused(self):
        down = urllib.error.HTTPError(
            linear.API, 502, "bad gateway", Message(), io.BytesIO(b"bad gateway")
        )
        cases = {
            "the land topic was taken off": (
                {REPO_READ: {"topics": [], "default_branch": "main"}},
                None,
                "shadow",
            ),
            "the default branch was renamed": (
                {
                    REPO_READ: {
                        "topics": [backlog.LAND_TOPIC],
                        "default_branch": "trunk",
                    }
                },
                None,
                "base not the default branch",
            ),
            "the default branch is no longer green": (
                {MAIN_CHECKS: check_runs("in_progress", None)},
                None,
                "default branch pending",
            ),
            "the card was moved": (
                {},
                FakeLinear(cards=[card(1, "Needs info")]),
                "card needs info",
            ),
            "the card was moved and its twin was not": (
                {},
                FakeLinear(
                    cards=[card(1, "In Review"), twin(1, "Needs info", ["att-1b"])]
                ),
                "card needs info",
            ),
            "the repo cannot be read": (
                {REPO_READ: gh_error("HTTP 502: Bad Gateway")},
                None,
                "gh api repos/o/r: HTTP 502: Bad Gateway",
            ),
            "the board cannot be read": ({}, down, "linear HTTP 502: bad gateway"),
            "the board reply is cut short": (
                {},
                http.client.IncompleteRead(b""),
                "IncompleteRead(0 bytes read)",
            ),
            "the board has no single owner": (
                {},
                FakeLinear(owners=2),
                "expected one human Linear admin as the owner, found 2",
            ),
        }
        for name, (replies, tracker, expected) in cases.items():
            with self.subTest(name):
                replies = {PR_READ: [STILL_OPEN, NOW_MERGED], MERGE: "", **replies}
                out = self.land(cleared(), replies, tracker=tracker)
                self.assertEqual(
                    out,
                    {
                        "landed": [],
                        "refused": [{"repo": "o/r", "pr": 12, "why": expected}],
                    },
                )
                self.assertEqual(self.merges(), [])
                self.assertEqual(self.ledger().get("landed", []), [])
                self.assertEqual(lands(plan(landable(), self.ledger(), DUE)), [12])

    def test_a_landing_reverted_after_the_plan_pauses_the_repo(self):
        L = cleared()
        L["landed"] = [landing(9, "s9")]
        replies = {
            PR_READ: [STILL_OPEN, NOW_MERGED],
            MERGE: "",
            HISTORY_READ: history(commit("This reverts commit s9.")),
        }
        out = self.land(L, replies)
        self.assertEqual(
            out["refused"], [{"repo": "o/r", "pr": 12, "why": "paused after a revert"}]
        )
        self.assertEqual(self.merges(), [])
        self.assertEqual([e["pr"] for e in self.ledger()["landed"]], [9])
        self.assertIn("findings_since", self.ledger())
        result = plan(landable(), self.ledger(), DUE)
        self.assertEqual(
            (lands(result), why(result)), ([], [(12, "paused after a revert")])
        )

    def test_a_pause_the_owner_lifted_is_not_put_back_by_the_same_revert(self):
        L = cleared()
        L["landed"] = [{**landing(9, "s9"), "reverted": False}]
        replies = {
            PR_READ: [STILL_OPEN, NOW_MERGED],
            MERGE: "",
            HISTORY_READ: history(commit("This reverts commit s9.")),
        }
        out = self.land(L, replies)
        self.assertEqual(out["landed"], [{"repo": "o/r", "pr": 12, "sha": "m9"}])

    def test_a_pull_request_whose_verdict_is_gone_is_refused(self):
        L = cleared()
        decided = plan(landable(), L, DUE)
        start(L, REVIEW, "t", DUE)
        for name, ledger, expected in [
            ("a review is running", L, "no verdict"),
            ("no entry", empty(), "not offered"),
        ]:
            with self.subTest(name):
                out = self.land(ledger, {PR_READ: [STILL_OPEN]}, decided=decided)
                self.assertEqual(
                    out["refused"], [{"repo": "o/r", "pr": 12, "why": expected}]
                )
                self.assertEqual(self.merges(), [])

    def test_a_verdict_with_a_value_missing_is_refused(self):
        for field, expected in [
            ("head", "not offered"),
            ("started", "open feedback"),
            ("finished", "lands none"),
        ]:
            with self.subTest(field):
                L = cleared()
                decided = plan(landable(), L, DUE)
                del L["tasks"][REVIEW][field]
                out = self.land(L, {PR_READ: [STILL_OPEN]}, decided=decided)
                self.assertEqual(
                    out["refused"], [{"repo": "o/r", "pr": 12, "why": expected}]
                )
                self.assertEqual(self.merges(), [])

    def test_a_pull_request_the_snapshot_does_not_list_is_refused(self):
        L = cleared()
        decided = plan(landable(), L, DUE)
        out = self.land(L, {PR_READ: [STILL_OPEN]}, cands(repo()), decided)
        self.assertEqual(
            out["refused"],
            [{"repo": "o/r", "pr": 12, "why": "issue not the owner's"}],
        )
        self.assertEqual(self.merges(), [])

    def test_a_merge_that_was_not_made_is_not_offered_again(self):
        refusal = "GraphQL: Pull request is not mergeable (mergePullRequest)"
        moved_on = pull(headRefOid="b" * 40, state="MERGED", mergeCommit={"oid": "m9"})
        cases = {
            "the merge command failed": (
                gh_error(f"X Pull request o/r#12 is not mergeable\n{refusal}\n"),
                STILL_OPEN,
                refusal,
            ),
            "the merge command said nothing and merged nothing": (
                "",
                STILL_OPEN,
                "merge not made",
            ),
            "another head was merged": ("", moved_on, "merge not made"),
        }
        for name, (merge, after, expected) in cases.items():
            with self.subTest(name):
                replies = {PR_READ: [STILL_OPEN, after], MERGE: merge}
                out = self.land(cleared(), replies)
                self.assertEqual(
                    out,
                    {
                        "landed": [],
                        "refused": [{"repo": "o/r", "pr": 12, "why": expected}],
                    },
                )
                self.assertEqual(len(self.merges()), 1)
                self.assertEqual(self.ledger().get("landed", []), [])
                result = plan(landable(), self.ledger(), DUE)
                self.assertEqual(
                    (lands(result), why(result)), ([], [(12, "merge not made")])
                )

    def test_a_merge_that_was_tried_is_not_made_by_running_the_same_plan_again(self):
        L, c = cleared(), landable()
        decided = plan(c, L, DUE)
        failed = {PR_READ: [STILL_OPEN], MERGE: gh_error("not mergeable")}
        self.land(L, failed, c, decided)
        again = {PR_READ: [STILL_OPEN, NOW_MERGED], MERGE: ""}
        out = self.land(self.ledger(), again, c, decided)
        self.assertEqual(
            out,
            {
                "landed": [],
                "refused": [{"repo": "o/r", "pr": 12, "why": "not offered"}],
            },
        )
        self.assertEqual(self.merges(), [])
        entry = self.ledger()["tasks"][REVIEW]
        self.assertEqual((entry["offered"], entry["tried"]), (None, HEAD))
        result = plan(c, self.ledger(), DUE)
        self.assertEqual((lands(result), why(result)), ([], [(12, "merge not made")]))

    def test_a_plan_that_offered_another_head_merges_nothing(self):
        L, c = cleared(), landable()
        decided = plan(c, L, DUE)
        decided["lands"][0]["head"] = "0" * 40
        out = self.land(L, {PR_READ: [STILL_OPEN, NOW_MERGED], MERGE: ""}, c, decided)
        self.assertEqual(
            out,
            {
                "landed": [],
                "refused": [{"repo": "o/r", "pr": 12, "why": "not offered"}],
            },
        )
        self.assertEqual(self.calls, [])
        self.assertEqual(self.ledger()["tasks"][REVIEW]["offered"], HEAD)

    def test_an_offer_with_no_head_or_for_another_verdict_merges_nothing(self):
        for name, offered, verdict, offer in [
            ("no head", None, HEAD, {"head": None}),
            ("no head key", None, HEAD, {}),
            ("a newer verdict", HEAD, "b" * 40, {"head": HEAD}),
        ]:
            with self.subTest(name):
                L, c = cleared(), landable()
                decided = plan(c, L, DUE)
                L["tasks"][REVIEW].update(offered=offered, head=verdict)
                decided["lands"][0] = {"repo": "o/r", "pr": 12, **offer}
                out = self.land(L, {}, c, decided)
                self.assertEqual(
                    out["refused"], [{"repo": "o/r", "pr": 12, "why": "not offered"}]
                )
                self.assertEqual(self.calls, [])
                self.assertEqual(self.ledger().get("landed", []), [])

    def test_a_merge_cut_off_midway_is_already_on_record(self):
        with self.assertRaises(KeyboardInterrupt):
            self.land(cleared(), {PR_READ: [STILL_OPEN], MERGE: KeyboardInterrupt()})
        (cut,) = self.ledger()["landed"]
        self.assertEqual((cut["pr"], cut["sha"]), (12, None))
        self.assertEqual(self.ledger()["tasks"][REVIEW]["tried"], HEAD)
        result = plan(landable(), self.ledger(), DUE)
        self.assertEqual((lands(result), why(result)), ([], [(12, "merge not made")]))

    def test_a_pull_request_that_cannot_be_read_is_refused_and_decided_again(self):
        cases = {
            "gh fails": (
                gh_error("HTTP 502: Bad Gateway"),
                "gh api graphql: HTTP 502: Bad Gateway",
            ),
            "gh prints no JSON": (
                "not json",
                "Expecting value: line 1 column 1 (char 0)",
            ),
        }
        for name, (unread, expected) in cases.items():
            with self.subTest(name):
                c = spread(13, 12)
                replies = {
                    "-F number=13": unread,
                    PR_READ: [STILL_OPEN, NOW_MERGED],
                    MERGE: "",
                }
                out = self.land(cleared("o/r#13:review", "o/r12#12:review"), replies, c)
                self.assertEqual(
                    out,
                    {
                        "landed": [{"repo": "o/r12", "pr": 12, "sha": "m9"}],
                        "refused": [{"repo": "o/r", "pr": 13, "why": expected}],
                    },
                )
                self.assertEqual([e["pr"] for e in self.ledger()["landed"]], [12])
                left = spread(13, 12)
                left["repos"] = left["repos"][:1]
                self.assertEqual(lands(plan(left, self.ledger(), DUE)), [13])

    def test_a_crash_on_the_second_keeps_the_first_landing(self):
        L, c = cleared(), landable()
        decided = plan(c, L, DUE)
        decided["lands"].append({"repo": "o/r"})
        with self.assertRaises(KeyError):
            self.land(L, {PR_READ: [STILL_OPEN, NOW_MERGED], MERGE: ""}, c, decided)
        self.assertEqual([e["pr"] for e in self.ledger().get("landed", [])], [12])
        self.assertEqual(
            [t["pr"] for t in json.loads(self.out.getvalue())["landed"]], [12]
        )

    def test_each_landing_counts_toward_the_day_it_is_made(self):
        before = datetime(2026, 10, 22, 21, 59, tzinfo=UTC)
        after = before + timedelta(minutes=2)
        c, L = spread(12, 13), cleared(REVIEW, "o/r13#13:review")
        decided = plan(c, L, DUE)
        L["landed"] = [
            landing(n, f"s{n}", at=before.isoformat(), repo="o/elsewhere")
            for n in range(2)
        ]
        replies = {
            PR_READ: [STILL_OPEN, NOW_MERGED],
            "-F number=13": [STILL_OPEN, NOW_MERGED],
            MERGE: "",
        }
        out = self.land(L, replies, c, decided, now=[before, before, after])
        self.assertEqual(self.outcome(out), ([12, 13], []))
        made = {e["pr"]: e["at"] for e in self.ledger()["landed"][2:]}
        self.assertEqual(made, {12: before.isoformat(), 13: after.isoformat()})

    def test_a_daily_limit_reached_after_the_plan_is_refused(self):
        L = cleared()
        decided = plan(landable(), L, DUE)
        L["landed"] = [
            landing(n, f"s{n}", at=DUE.isoformat(), repo="o/elsewhere")
            for n in range(3)
        ]
        out = self.land(L, {PR_READ: [STILL_OPEN]}, decided=decided, now=DUE)
        self.assertEqual(
            out["refused"], [{"repo": "o/r", "pr": 12, "why": "daily limit"}]
        )
        self.assertEqual(self.merges(), [])

    def test_a_merge_that_cannot_be_read_back_is_not_offered_again(self):
        for name, after, merge, said in [
            ("gh fails", gh_error("HTTP 502: Bad Gateway"), "", "merge not made"),
            ("gh prints no JSON", "not json", "", "merge not made"),
            ("the merge reply was lost too", "not json", gh_error("EOF"), "EOF"),
        ]:
            with self.subTest(name):
                out = self.land(cleared(), {PR_READ: [STILL_OPEN, after], MERGE: merge})
                self.assertEqual(
                    out,
                    {
                        "landed": [],
                        "refused": [{"repo": "o/r", "pr": 12, "why": said}],
                    },
                )
                self.assertEqual(len(self.merges()), 1)
                (unconfirmed,) = self.ledger()["landed"]
                self.assertEqual((unconfirmed["pr"], unconfirmed["sha"]), (12, None))
                result = plan(landable(), self.ledger(), DUE)
                self.assertEqual(
                    (lands(result), why(result)), ([], [(12, "merge not made")])
                )


STATUS = backlog.STATUS_MARKER


def status_run(kind, status, note="", attempt=1, key="o/r#5:triage"):
    return {
        "key": key,
        "kind": kind,
        "started": "2026-10-21T10:00:00+00:00",
        "finished": None if status == "running" else "2026-10-21T10:30:00+00:00",
        "status": status,
        "note": note,
        "attempt": attempt,
    }


def body_of(*runs, report=None):
    return backlog.status_body(
        {"comment": None, "runs": list(runs), "report": report}, NOW
    )


def raw_comment(body, at, author=OWNER):
    return {
        "author": {"login": author},
        "createdAt": at,
        "body": body,
    }


def raw_issue(*comments):
    return {
        "number": 5,
        "title": "t",
        "body": "b",
        "createdAt": "2026-09-01T00:00:00Z",
        "author": {"login": OWNER},
        "labels": {"nodes": []},
        "comments": {"nodes": list(comments)},
    }


class StatusCommentTest(unittest.TestCase):
    def test_a_key_names_the_thread_its_status_comment_lives_on(self):
        cases = {
            "o/r#5:triage": ("o/r", 5, "triage"),
            "o/r#5:build": ("o/r", 5, "build"),
            "o/r#12:review": ("o/r", 12, "review"),
            "o/r#7": ("o/r", 7, "pr"),
            "o/r:fix-main": None,
            "o/r:add-ci": None,
            "o/r:scan": None,
            "o/r:dep:pip:requests": None,
        }
        for key, expected in cases.items():
            with self.subTest(key):
                self.assertEqual(backlog.thread_for(key), expected)

    def test_each_state_shows_its_badge_headline_move_and_progress(self):
        pr_url = "https://github.com/o/r/pull/12"
        cases = [
            (
                status_run("triage", "running"),
                "probe-work",
                "Probe is triaging this issue",
                None,
                "Triage ● → Approval ○ → Build ○ → Review ○ → Land ○",
            ),
            (
                status_run("triage", "needs-approval"),
                "probe-wait",
                "Probe is waiting on you",
                "drag the card to **Approved** in Linear",
                "Triage ✓ → Approval ● → Build ○ → Review ○ → Land ○",
            ),
            (
                status_run("triage", "needs-repro", "which version?"),
                "probe-wait",
                "Probe is waiting on you",
                "Reply on this issue.",
                "Triage ● → Approval ○ → Build ○ → Review ○ → Land ○",
            ),
            (
                status_run("triage", "not-actionable", "duplicate of #3"),
                "probe-happy",
                "Done: duplicate of #3",
                None,
                "Triage ✓ → Approval ○ → Build ○ → Review ○ → Land ○",
            ),
            (
                status_run("build", "running"),
                "rivet-work",
                "Rivet is building the approved plan",
                None,
                "Triage ✓ → Approval ✓ → Build ● → Review ○ → Land ○",
            ),
            (
                status_run("build", "fix-pending", f"opened {pr_url}"),
                "rivet-idle",
                f"Rivet opened [a pull request]({pr_url}); progress continues there",
                None,
                "Triage ✓ → Approval ✓ → Build ✓ → Review ● → Land ○",
            ),
            (
                status_run("build", "blocked", "tests need a database"),
                "rivet-alarm",
                "Rivet is blocked",
                "tests need a database",
                "Triage ✓ → Approval ✓ → Build ✗ → Review ○ → Land ○",
            ),
            (
                status_run("build", "failed", "crashed"),
                "rivet-idle",
                "Rivet hit an error and is retrying next hour",
                None,
                "Triage ✓ → Approval ✓ → Build ● → Review ○ → Land ○",
            ),
            (
                status_run("review", "no-land", f"not_trivial {HEAD}"),
                "rivet-wait",
                "Rivet is waiting on your review",
                "Review the pull request.",
                "Build ✓ → Review ● → Land ○",
            ),
            (
                status_run("review", "land", f"clean {HEAD}"),
                "rivet-wait",
                "Rivet cleared this pull request to land",
                "Lands no sooner than 2026-10-22 12:30 if the land gate still passes. To stop it: add the `agent:hold` label",
                "Build ✓ → Review ✓ → Land ●",
            ),
            (
                status_run("pr", "running"),
                "patch-work",
                "Patch is updating this pull request",
                None,
                "Update ● → Review ○ → Land ○",
            ),
            (
                status_run("pr", "done", "rebased"),
                "patch-happy",
                "Done: rebased",
                None,
                "Update ✓ → Review ○ → Land ○",
            ),
        ]
        for r, badge, headline, move, progress in cases:
            with self.subTest(f"{r['kind']} {r['status']}"):
                lines = body_of(r).splitlines()
                self.assertEqual(lines[0], STATUS)
                self.assertIn(f'src="{backlog.BADGE_URL}/{badge}.svg"', lines[1])
                self.assertIn(f"**{headline}**", lines)
                moves = [ln for ln in lines if ln.startswith("> **Your move:** ")]
                if move:
                    (said_,) = moves
                    self.assertIn(move, said_)
                else:
                    self.assertEqual(moves, [])
                self.assertIn(f"`{progress}`", lines)
                self.assertIn('<br clear="left">', lines)
                tries = "review round 1" if r["kind"] == "review" else "attempt 1 of 2"
                self.assertTrue(
                    lines[-1].startswith(f"<sub>Updated 2026-10-21 14:00 · {tries} ·")
                )

    def test_an_ended_thread_is_short_whatever_its_last_run_said(self):
        pr_url = "https://github.com/o/r/pull/12"
        landed = {"pr": pr_url, "sha": "c" * 40, "reason": None}
        by_hand = {"pr": None, "sha": None, "reason": None}
        commit_link = f"[`ccccccc`](https://github.com/o/r/commit/{'c' * 40})"
        cases = [
            ("review", "land", landed, "happy", f"Landed as {commit_link}."),
            ("review", "no-land", landed, "happy", f"Landed as {commit_link}."),
            ("review", "running", landed, "happy", f"Landed as {commit_link}."),
            ("pr", "blocked", landed, "happy", f"Landed as {commit_link}."),
            ("review", "no-land", by_hand, "idle", "Closed without merging."),
            (
                "build",
                "fix-pending",
                {**landed, "reason": "COMPLETED"},
                "happy",
                f"Done. Fixed by [#12]({pr_url}), landed as {commit_link}.",
            ),
            (
                "triage",
                "needs-approval",
                {**by_hand, "reason": "NOT_PLANNED"},
                "idle",
                "Closed as not planned.",
            ),
            (
                "triage",
                "needs-repro",
                {**by_hand, "reason": "COMPLETED"},
                "happy",
                "Closed as completed.",
            ),
        ]
        for kind, status, end, robot, headline in cases:
            with self.subTest(f"{kind} {status} {headline}"):
                thread = {
                    "comment": 7,
                    "runs": [status_run(kind, status)],
                    "report": "the report",
                    "ended": {"at": "2026-10-21T11:00:00Z", **end},
                }
                body = backlog.status_body(thread, NOW)
                answered = "All review findings were answered. " * (status == "land")
                self.assertIn(f"**{answered}{headline}**", body.splitlines())
                self.assertIn(f'-{robot}.svg"', body)
                self.assertNotIn("Your move", body)
                self.assertIn("<details><summary>Latest report</summary>", body)
                self.assertEqual("Land ✓`" in body, bool(end["sha"]))

    def test_a_verdict_the_land_gate_holds_asks_the_owner_to_merge(self):
        thread = {
            "comment": 7,
            "runs": [status_run("review", "land", f"clean {HEAD}")],
            "report": None,
            "held": "shadow",
        }
        body = backlog.status_body(thread, NOW)
        self.assertIn("**Rivet is waiting on your review**", body)
        self.assertIn("merge it yourself: the land gate holds it (shadow).", body)
        self.assertNotIn("Lands no sooner", body)

    def test_a_done_dependency_pull_request_in_the_review_lane_asks_the_owner(self):
        for status, asks in [("done", True), ("running", False), ("failed", False)]:
            with self.subTest(status):
                thread = {
                    "comment": 7,
                    "runs": [status_run("pr", status, "no fix needed", key="o/r#7")],
                    "report": None,
                    "review": True,
                }
                body = backlog.status_body(thread, NOW)
                self.assertEqual("**Patch is waiting on your review**" in body, asks)
                self.assertEqual("**Your move:** Review this pull" in body, asks)
                self.assertEqual("`Update ✓ → Review ● → Land ○`" in body, asks)

    def test_plan_reads_the_review_lane_from_the_needs_review_label(self):
        ledger = empty()
        run = status_run("pr", "done", key="o/r#7")
        ledger["threads"] = {"o/r#7": {"comment": 7, "runs": [run], "report": None}}
        thread = ledger["threads"]["o/r#7"]
        for labels, review, unsent in [
            ([], False, None),
            (["needs-review"], True, True),
        ]:
            plan(cands(repo(prs=[pr(7, labels=labels)])), ledger, NOW)
            self.assertEqual((thread["review"], thread.get("unsent")), (review, unsent))

    def test_the_report_and_history_sit_in_their_own_details(self):
        report = "## Verdict\n**Feedback read to:** x\n"
        body = body_of(
            status_run("triage", "needs-approval", "plan\nposted"),
            status_run("build", "fix-pending", "x" * 300, key="o/r#5:build"),
            report=report,
        )
        self.assertTrue(body.startswith(STATUS))
        self.assertIn(
            "<details open><summary>Latest report</summary>\n\n## Verdict\n**Feedback read to:** x\n\n</details>",
            body,
        )
        history = body.split("History (2 runs)</summary>\n\n")[1].split(
            "\n\n</details>"
        )[0]
        first, second = history.splitlines()
        self.assertEqual(
            first, "- 10-21 12:00–12:30 triage: needs-approval — plan posted"
        )
        self.assertTrue(
            second.startswith("- 10-21 12:00–12:30 build: fix-pending — xxx")
        )
        self.assertTrue(second.endswith("x…"))
        self.assertIn("History (1 run)", body_of(status_run("pr", "running")))
        self.assertNotIn("Latest report", body_of(status_run("pr", "running")))

    def test_a_report_too_long_for_one_comment_is_cut(self):
        body = body_of(status_run("review", "no-land"), report="y" * 100_000)
        self.assertLess(len(body), 65_000)
        self.assertIn("_Report cut to fit one comment._", body)
        self.assertTrue(body.rstrip().endswith("this comment is edited in place</sub>"))

    def test_a_status_comment_neither_is_nor_hides_the_owners_reply_on_an_issue(self):
        agent = raw_comment(f"{backlog.AGENT_MARKER}\nplan", "2026-10-21T09:00:00Z")
        status = raw_comment(
            f"\n{STATUS}\nstatus", "2026-10-21T11:00:00Z", backlog.AGENT
        )
        record = backlog.issue_record(raw_issue(agent, status), OWNER)
        self.assertFalse(backlog.owner_replied(record, [], OWNER))
        reply = raw_comment("here is the repro", "2026-10-21T10:00:00Z")
        record = backlog.issue_record(raw_issue(agent, reply, status), OWNER)
        self.assertTrue(backlog.owner_replied(record, [], OWNER))

    def test_a_status_comment_on_a_pull_request_is_never_feedback(self):
        edited = "2026-10-21T13:00:00Z"
        status = said(
            AGENT, "2026-10-21T13:00:00Z", body=f"{STATUS}\nRivet", edited=edited
        )
        review = review_of(pull(comments=[status]))
        self.assertEqual(
            (review["feedback_at"], review["owner_feedback_at"], review["unresolved"]),
            (None, None, 0),
        )
        fields = {
            k: review[k] for k in ("feedback_at", "owner_feedback_at", "unresolved")
        }
        self.assertEqual(
            rounds(plan(reviewable(agent_pr(**fields)), reviewed(), LATER)), []
        )
        self.assertEqual(
            lands(plan(landable(agent_pr(**fields)), cleared(), DUE)), [12]
        )
        owner = review_of(pull(comments=[said(ME, edited)]))
        fields = {
            k: owner[k] for k in ("feedback_at", "owner_feedback_at", "unresolved")
        }
        self.assertEqual(
            rounds(plan(reviewable(agent_pr(**fields)), reviewed(), LATER)),
            [(REVIEW, 2)],
        )
        self.assertEqual(lands(plan(landable(agent_pr(**fields)), cleared(), DUE)), [])

    def test_a_failed_github_call_prints_one_line_and_never_raises(self):
        thread = {
            "comment": None,
            "runs": [status_run("pr", "running")],
            "report": None,
        }
        for error in (
            RuntimeError("gh api: HTTP 502\nbad gateway"),
            FileNotFoundError("gh"),
            ValueError("not json"),
        ):
            with (
                self.subTest(repr(error)),
                mock.patch.object(backlog, "gh", side_effect=error),
                mock.patch("sys.stderr", new_callable=io.StringIO) as err,
            ):
                backlog.upsert_status("o/r", 7, thread, NOW)
                (line,) = err.getvalue().splitlines()
                self.assertTrue(
                    line.startswith("status comment for o/r#7 not updated: ")
                )

    def test_a_comment_is_edited_by_id_and_posted_again_once_it_is_gone(self):
        thread = {"comment": 3, "runs": [status_run("pr", "running")], "report": None}
        patched, calls = fake_gh(
            {
                "graphql": NO_COMMENTS,
                "comments/3": gh_error("gh: Not Found (HTTP 404)"),
                "issues/7/comments": {"id": 9},
            }
        )
        with patched:
            backlog.upsert_status("o/r", 7, thread, NOW)
        self.assertEqual(thread["comment"], 9)
        self.assertEqual(
            [c.split(" -F ")[0].split(" -f ")[0] for c in calls],
            [
                "gh api -X PATCH repos/o/r/issues/comments/3",
                "gh api graphql",
                "gh api repos/o/r/issues/7/comments",
            ],
        )
        patched, calls = fake_gh({"comments/9": {"id": 9}})
        with patched:
            backlog.upsert_status("o/r", 7, thread, NOW)
        self.assertEqual(len(calls), 1)
        self.assertEqual(thread["comment"], 9)

    def test_a_comment_on_an_archived_repo_is_not_tried_again(self):
        thread = {"comment": 3, "runs": [status_run("pr", "running")], "report": None}
        gone = "gh: Repository was archived so is read-only. (HTTP 403)"
        patched, _ = fake_gh({"comments/3": gh_error(gone)})
        with patched, mock.patch("sys.stderr", new_callable=io.StringIO):
            self.assertTrue(backlog.upsert_status("o/r", 7, thread, NOW))

    def test_start_and_finish_post_then_edit_the_status_and_keep_the_report(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(snap(backlog_repo(issue(5)), cards=[asked(5)])))
            cli(path, "plan", str(cpath), "th")
            cli(path, "start", "o/r#5:triage", "task-1")
            report = Path(d, "work", "o-r-5-triage.report.md")
            report.write_text("## Plan\nship it\n")
            cli(path, "finish", "o/r#5:triage", "needs-approval", "plan posted")
            thread = json.loads(path.read_text())["threads"]["o/r#5"]
            self.assertEqual(thread["comment"], 7)
            self.assertEqual(thread["report"], "## Plan\nship it\n")
            self.assertEqual(
                [(r["key"], r["status"], r["note"]) for r in thread["runs"]],
                [("o/r#5:triage", "needs-approval", "plan posted")],
            )
            self.assertFalse(report.exists())
            calls = Path(d, "bin", "calls").read_text().splitlines()
            self.assertEqual(
                [c.split(" -F ")[0] for c in calls],
                [
                    "api repos/o/r/issues/5/comments",
                    "api -X PATCH repos/o/r/issues/comments/7",
                ],
            )

    def test_a_failed_last_review_round_waits_on_the_owner_instead_of_retrying(self):
        run = {**status_run("review", "failed", "crashed"), "attempt": 3}
        body = body_of(run)
        self.assertIn("Rivet is waiting on your review", body)
        self.assertNotIn("retrying", body)

    def test_a_report_cut_inside_a_code_block_closes_it(self):
        report = "```\n" + "line\n" * 20000
        body = body_of(status_run("triage", "needs-approval"), report=report)
        self.assertLessEqual(len(body), backlog.COMMENT_LIMIT)
        cut = body.split("<details open>")[1].split("_Report cut")[0]
        self.assertEqual(cut.count("```") % 2, 0)

    def test_a_task_released_before_it_started_posts_no_status(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(snap(backlog_repo(issue(5)), cards=[asked(5)])))
            cli(path, "plan", str(cpath), "th")
            cli(path, "finish", "o/r#5:triage", "failed", "card moves not applied")
            self.assertNotIn("threads", json.loads(path.read_text()))
            self.assertFalse(Path(d, "bin", "calls").exists())

    def test_a_report_that_is_not_a_file_never_loses_the_finish(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(snap(backlog_repo(issue(5)), cards=[asked(5)])))
            cli(path, "plan", str(cpath), "th")
            cli(path, "start", "o/r#5:triage", "task-1")
            Path(d, "secret").write_text("TOKEN-abc")
            Path(d, "work", "o-r-5-triage.report.md").symlink_to(Path(d, "secret"))
            cli(path, "finish", "o/r#5:triage", "needs-approval", "plan posted")
            ledger = json.loads(path.read_text())
            self.assertEqual(
                ledger["tasks"]["o/r#5:triage"]["status"], "needs-approval"
            )
            self.assertIsNone(ledger["threads"]["o/r#5"]["report"])
            report = Path(d, "work", "o-r-5-triage.report.md")
            os.link(Path(d, "secret"), report)
            backlog.track_run(ledger, "o/r#5:triage", Path(d, "work"))
            self.assertIsNone(ledger["threads"]["o/r#5"]["report"])
            report.unlink(missing_ok=True)
            report.mkdir()
            with mock.patch("sys.stderr", new_callable=io.StringIO):
                backlog.track_run(ledger, "o/r#5:triage", Path(d, "work"))

    def test_the_ledger_lock_is_free_while_the_status_comment_is_written(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(snap(backlog_repo(issue(5)), cards=[asked(5)])))
            cli(path, "plan", str(cpath), "th")
            env = cli_env(path)
            gh = Path(d, "bin", "gh")
            gh.write_text(
                f"#!{sys.executable}\n"
                "import fcntl, sys\n"
                f"if 'graphql' in sys.argv: sys.exit(print({json.dumps(NO_COMMENTS)!r}))\n"
                f"f = open({str(path.with_suffix('.lock'))!r}, 'a')\n"
                "try:\n"
                "    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
                "    said = 'free'\n"
                "except OSError:\n"
                "    said = 'locked'\n"
                f"open({str(Path(d, 'bin', 'calls'))!r}, 'a').write(said + '\\n')\n"
                "print('{\"id\": 7}')\n"
            )
            subprocess.run(
                [sys.executable, SCRIPT, "start", "o/r#5:triage", "task-1"],
                env=env,
                check=True,
                capture_output=True,
            )
            self.assertEqual(Path(d, "bin", "calls").read_text(), "free\n")
            self.assertEqual(
                json.loads(path.read_text())["threads"]["o/r#5"]["comment"], 7
            )

    def test_a_finish_during_starts_post_edits_the_same_comment(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(snap(backlog_repo(issue(5)), cards=[asked(5)])))
            cli(path, "plan", str(cpath), "th")
            env = cli_env(path)
            calls, first, done = Path(d, "calls"), Path(d, "first"), Path(d, "done")
            finish = [sys.executable, str(SCRIPT), "finish", "o/r#5:triage"]
            Path(d, "bin", "gh").write_text(
                f"#!{sys.executable}\n"
                "import os, subprocess, sys, time\n"
                f"if 'graphql' in sys.argv: sys.exit(print({json.dumps(NO_COMMENTS)!r}))\n"
                "body = open([a for a in sys.argv if a.startswith('body=@')][0][6:]).read()\n"
                "head = [ln for ln in body.splitlines() if ln.startswith('**')][0]\n"
                f"with open({str(calls)!r}, 'a') as f:\n"
                "    f.write(' '.join(x for x in sys.argv[1:] if not x.startswith('body=')) + ' | ' + head + '\\n')\n"
                f"if not os.path.exists({str(first)!r}):\n"
                f"    open({str(first)!r}, 'w').close()\n"
                f"    cmd = {finish!r} + ['needs-approval', 'plan posted']\n"
                "    subprocess.Popen(['sh', '-c', '\"$@\"; touch ' + "
                f"{str(done)!r}, 'sh', *cmd], start_new_session=True,\n"
                "    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                "    time.sleep(1)\n"
                "    print('{\"id\": 7}')\n"
                "else:\n"
                "    print('{\"id\": 8}')\n"
            )
            subprocess.run(
                [sys.executable, SCRIPT, "start", "o/r#5:triage", "task-1"],
                env=env,
                check=True,
                capture_output=True,
            )
            for _ in range(200):
                if done.exists():
                    break
                time.sleep(0.1)
            said = calls.read_text().splitlines()
            self.assertEqual(
                [ln.split(" | ")[0] for ln in said],
                [
                    "api repos/o/r/issues/5/comments -F",
                    "api -X PATCH repos/o/r/issues/comments/7 -F",
                ],
            )
            self.assertTrue(said[-1].endswith("**Probe is waiting on you**"))
            self.assertEqual(
                json.loads(path.read_text())["threads"]["o/r#5"]["comment"], 7
            )

    def test_a_report_stays_until_the_finish_is_saved(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(snap(backlog_repo(issue(5)), cards=[asked(5)])))
            cli(path, "plan", str(cpath), "th")
            cli(path, "start", "o/r#5:triage", "task-1")
            report = Path(d, "work", "o-r-5-triage.report.md")
            report.write_text("## Plan\n")
            argv = ["backlog.py", "finish", "o/r#5:triage", "needs-approval", "x"]
            with (
                mock.patch.object(backlog, "LEDGER", path),
                mock.patch.object(backlog, "WORK", Path(d, "work")),
                mock.patch.object(backlog, "save_ledger", side_effect=OSError("full")),
                mock.patch.object(sys, "argv", argv),
                mock.patch("sys.stdout", new_callable=io.StringIO),
                self.assertRaises(OSError),
            ):
                backlog.main()
            self.assertTrue(report.exists())

    def test_a_huge_report_is_read_only_as_far_as_a_comment_can_show(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(snap(backlog_repo(issue(5)), cards=[asked(5)])))
            cli(path, "plan", str(cpath), "th")
            cli(path, "start", "o/r#5:triage", "task-1")
            Path(d, "work", "o-r-5-triage.report.md").write_text("x" * 2_000_000)
            cli(path, "finish", "o/r#5:triage", "needs-approval", "x")
            report = json.loads(path.read_text())["threads"]["o/r#5"]["report"]
            self.assertEqual(len(report), 4 * backlog.COMMENT_LIMIT)

    def test_an_unclosed_fence_of_any_kind_is_closed_before_the_history(self):
        for report in (
            "~~~~python\ncode",
            "````\nx\n```\nstill code",
            "```\n" + "y\n" * 70000,
            "```lang`bad\n~~~\ncontent",
        ):
            with self.subTest(report[:12]):
                body = body_of(status_run("triage", "needs-approval"), report=report)
                inside = body.split("<details open>")[1].split("</details>")[0]
                fences = [
                    ln for ln in inside.splitlines() if ln.startswith(("```", "~~~"))
                ]
                opener = report.split("\n")[0].removesuffix("python")
                self.assertEqual(fences[-1], "~~~" if "`bad" in opener else opener)
                self.assertLessEqual(len(body), backlog.COMMENT_LIMIT)

    def test_a_snapshot_taken_before_the_landing_does_not_reopen_the_thread(self):
        end = {"at": NOW.isoformat(), "reason": None, "pr": "u", "sha": "m9"}
        for minutes, kept in ((-5, end), (5, None)):
            with self.subTest(minutes):
                L = empty()
                L["threads"] = {"o/r#12": {"runs": [], "ended": end}}
                c = reviewable()
                c["generated"] = (NOW + timedelta(minutes=minutes)).isoformat()
                plan(c, L, NOW)
                self.assertEqual(L["threads"]["o/r#12"]["ended"], kept)

    def test_plan_blocking_a_finished_task_updates_its_status(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(cands(repo(prs=[pr(1)]))))
            cli(path, "plan", str(cpath), "th")
            cli(path, "start", "o/r#1", "task-1")
            cli(path, "finish", "o/r#1", "done", "rebased")
            ledger = json.loads(path.read_text())
            ledger["tasks"]["o/r#1"]["finished"] = "2026-01-01T00:00:00+00:00"
            path.write_text(json.dumps(ledger))
            cli(path, "plan", str(cpath), "th")
            thread = json.loads(path.read_text())["threads"]["o/r#1"]
            self.assertEqual(
                (thread["runs"][-1]["status"], thread["runs"][-1]["note"]),
                ("blocked", f"rebased\n{backlog.STALE_NOTE}"),
            )
            calls = Path(d, "bin", "calls").read_text().splitlines()
            self.assertEqual(
                calls[-1].split(" -F ")[0], "api -X PATCH repos/o/r/issues/comments/7"
            )

    def test_a_long_history_still_fits_one_comment(self):
        runs = [
            {**status_run("review", "no-land", "x" * 300), "attempt": i}
            for i in range(2000)
        ]
        body = body_of(*runs, report="r" * 70000)
        self.assertLessEqual(len(body), backlog.COMMENT_LIMIT)
        self.assertIn("History (2000 runs)", body)

    def test_a_new_status_comment_is_posted_once_even_when_github_errs(self):
        thread = {
            "comment": None,
            "runs": [status_run("pr", "running")],
            "report": None,
        }
        patched, calls = fake_gh(
            {"graphql": NO_COMMENTS, "issues/7/comments": gh_error("gh: HTTP 502")}
        )
        with patched, mock.patch("sys.stderr", new_callable=io.StringIO):
            self.assertFalse(backlog.upsert_status("o/r", 7, thread, NOW))
        self.assertEqual(len([c for c in calls if "issues/7/comments" in c]), 1)

    def test_a_comment_whose_creation_reply_was_lost_is_found_and_edited(self):
        def found(*comments):
            nodes = [
                {"databaseId": i, "author": {"login": who}, "body": body}
                for i, who, body in comments
            ]
            return {
                "data": {
                    "repository": {
                        "issueOrPullRequest": {"comments": {"nodes": nodes}}
                    },
                }
            }

        cases = [
            (
                found((5, backlog.AGENT, f"{STATUS}\nold"), (6, "intruder", STATUS)),
                {"comments/5": {"id": 5}},
                "gh api -X PATCH repos/o/r/issues/comments/5",
                5,
            ),
            (
                found((6, "intruder", STATUS), (8, backlog.AGENT, "a plain reply")),
                {"issues/7/comments": {"id": 9}},
                "gh api repos/o/r/issues/7/comments",
                9,
            ),
        ]
        for reply, more, write, kept in cases:
            with self.subTest(write):
                thread = {
                    "comment": None,
                    "runs": [status_run("pr", "running")],
                    "report": None,
                }
                patched, calls = fake_gh({"graphql": reply, **more})
                with patched:
                    backlog.upsert_status("o/r", 7, thread, NOW)
                self.assertEqual(
                    [c.split(" -F ")[0].split(" -f ")[0] for c in calls],
                    ["gh api graphql", write],
                )
                self.assertEqual(thread["comment"], kept)

    def test_a_long_unclosed_fence_still_fits_one_comment(self):
        report = "`" * 3000 + "\n" + "x\n" * 40000
        body = body_of(status_run("triage", "needs-approval"), report=report)
        self.assertLessEqual(len(body), backlog.COMMENT_LIMIT)
        self.assertIn("\n" + "`" * 3000 + "\n", body.split("<details open>")[1])

    def test_plan_drops_a_report_left_by_an_earlier_run(self):
        with tempfile.TemporaryDirectory() as d:
            path, cpath = Path(d, "ledger.json"), Path(d, "c.json")
            cpath.write_text(json.dumps(snap(backlog_repo(issue(5)), cards=[asked(5)])))
            stale = Path(d, "work", "o-r-5-triage.report.md")
            stale.parent.mkdir()
            stale.write_text("old run")
            cli(path, "plan", str(cpath), "th")
            self.assertFalse(stale.exists())


if __name__ == "__main__":
    unittest.main()
