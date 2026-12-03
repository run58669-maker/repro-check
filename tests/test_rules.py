"""Tests for the rules the application owns. No model and no network."""

from __future__ import annotations

import io
import json
import logging
import sys
import pathlib
import urllib.error

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
logging.disable(logging.INFO)

import repro_check as rc  # noqa: E402


def call(tool_obj, **kwargs):
    """Call the Python function behind an @tool object."""

    for name in ("__wrapped__", "fn", "func", "function", "handler", "callable"):
        inner = getattr(tool_obj, name, None)
        if callable(inner):
            return inner(**kwargs)
    return tool_obj(**kwargs)


def verdict(**overrides) -> rc.Verdict:
    base = dict(
        has_steps=True,
        has_expected=True,
        has_actual=True,
        has_evidence=True,
        has_version=True,
        missing=[],
        possible_duplicates=[],
        verdict="ready",
        next_step="File it.",
    )
    base.update(overrides)
    return rc.Verdict(**base)


SEEN = {719: {"title": "An invalid optional task_update", "state": "open", "url": "https://example.test/719"}}


@pytest.fixture(autouse=True)
def fresh_state():
    rc._state.update(repo="openminion/openminion", calls=[], seen={}, verdict=None, verdict_error=None)
    yield


def test_duplicate_the_search_returned_is_kept():
    v = verdict(verdict="likely_duplicate", possible_duplicates=[rc.Duplicate(number=719, why="same")])
    final, confirmed, dropped = rc.settle(v, SEEN)
    assert final == "likely_duplicate"
    assert [d["number"] for d in confirmed] == [719]
    assert confirmed[0]["url"] == "https://example.test/719"
    assert dropped == []


def test_issue_number_the_search_never_returned_is_dropped():
    v = verdict(verdict="likely_duplicate", possible_duplicates=[rc.Duplicate(number=4242, why="made up")])
    final, confirmed, dropped = rc.settle(v, SEEN)
    assert confirmed == []
    assert dropped == [4242]
    assert final == "ready"


def test_unconfirmed_duplicate_with_gaps_becomes_needs_work():
    v = verdict(
        verdict="likely_duplicate",
        has_expected=False,
        missing=["expected behaviour"],
        possible_duplicates=[rc.Duplicate(number=4242, why="made up")],
    )
    assert rc.settle(v, SEEN)[0] == "needs_work"


def test_ready_with_a_failed_core_check_becomes_needs_work():
    assert rc.settle(verdict(has_evidence=False), SEEN)[0] == "needs_work"


def test_missing_version_alone_does_not_block_ready():
    assert rc.settle(verdict(has_version=False), SEEN)[0] == "ready"


def submit(**overrides):
    args = dict(
        has_steps=True,
        has_expected=True,
        has_actual=True,
        has_evidence=True,
        has_version=True,
        missing=[],
        duplicate_numbers=[],
        duplicate_reasons=[],
        verdict="ready",
        next_step="File it.",
    )
    args.update(overrides)
    return call(rc.submit_verdict, **args)


def test_submit_verdict_records_a_valid_verdict():
    assert submit(verdict=" Needs_Work ", missing=["steps"]) == "verdict recorded"
    assert rc._state["verdict"].verdict == "needs_work"


def test_submit_verdict_rejects_an_unknown_verdict_value():
    reply = submit(verdict="maybe")
    assert reply.startswith("rejected")
    assert rc._state["verdict"] is None
    assert rc._state["verdict_error"]


def test_submit_verdict_pairs_numbers_with_reasons_and_tolerates_missing_reasons():
    submit(verdict="likely_duplicate", duplicate_numbers=[719, 895], duplicate_reasons=["same cause"])
    dups = rc._state["verdict"].possible_duplicates
    assert [(d.number, d.why) for d in dups] == [(719, "same cause"), (895, "")]


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_search_issues_records_hits_and_sends_no_credentials(monkeypatch):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = {k.lower(): v for k, v in request.header_items()}
        payload = {"items": [{"number": 719, "title": "T", "state": "open", "html_url": "u"}]}
        return FakeResponse(json.dumps(payload).encode())

    monkeypatch.setattr(rc.urllib.request, "urlopen", fake_urlopen)
    out = call(rc.search_issues, query='task_update "objective" start; rm -rf')
    assert out == "#719 [open] T"
    assert 719 in rc._state["seen"]
    assert "authorization" not in captured["headers"]
    assert "repo%3Aopenminion/openminion" in captured["url"] or "repo%3Aopenminion%2Fopenminion" in captured["url"]
    assert "%22" not in captured["url"] and "%3B" not in captured["url"]


def test_search_issues_stops_at_the_budget(monkeypatch):
    def fake_urlopen(request, timeout):
        return FakeResponse(b'{"items": []}')

    monkeypatch.setattr(rc.urllib.request, "urlopen", fake_urlopen)
    for _ in range(rc.MAX_SEARCHES):
        assert call(rc.search_issues, query="a b") == "no matching issues"
    assert "budget" in call(rc.search_issues, query="a b")
    assert len(rc._state["calls"]) == rc.MAX_SEARCHES


def test_search_issues_reports_http_errors_without_raising(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 403, "rate limited", {}, None)

    monkeypatch.setattr(rc.urllib.request, "urlopen", fake_urlopen)
    assert call(rc.search_issues, query="a b") == "search failed with HTTP 403"
    assert rc._state["calls"] == [{"query": "a b", "error": 403}]


class FakeResult:
    def __init__(self, text):
        self.text = text


class FakeAgent:
    def __init__(self, replies, log, sid):
        self.replies, self.log, self.sid = replies, log, sid

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, message, timeout_seconds=None):
        self.log.append(self.sid)
        return FakeResult(self.replies.pop(0))


CANNED = "openminion: I could not safely update the task conditions. Please restate."


def test_run_turn_retries_in_a_fresh_session_when_the_runtime_sends_its_canned_reply():
    replies, log, ran = [CANNED, "done"], [], {"tool": False}

    def make(sid):
        return FakeAgent(replies, log, sid)

    result, attempts = rc.run_turn(make, "m", session_id="s", timeout=5, done=lambda: ran["tool"])
    assert (result.text, attempts) == ("done", 2)
    assert log == ["s-1", "s-2"]


def test_run_turn_gives_up_after_max_attempts():
    replies, log = [CANNED] * rc.MAX_ATTEMPTS, []
    result, attempts = rc.run_turn(lambda sid: FakeAgent(replies, log, sid), "m", session_id="s", timeout=5, done=lambda: False)
    assert attempts == rc.MAX_ATTEMPTS
    assert len(log) == rc.MAX_ATTEMPTS
    assert rc.CANNED_CLARIFY in result.text


def test_run_turn_does_not_retry_when_the_tool_ran():
    replies, log = [CANNED], []
    _, attempts = rc.run_turn(lambda sid: FakeAgent(replies, log, sid), "m", session_id="s", timeout=5, done=lambda: True)
    assert attempts == 1
