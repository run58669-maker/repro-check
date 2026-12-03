"""repro-check: pre-flight a bug report before you file it.

Reads a draft bug report (Markdown or plain text), searches the target
repository's existing issues with a read-only tool, checks the draft against
the four things a maintainer needs (steps, expected, actual, evidence), and
prints one structured verdict.

Two OpenMinion turns in one session:
  1. a tool turn: the model must call `search_issues` and name candidates;
  2. a verdict turn: the model must call `submit_verdict`; its arguments are
     validated with Pydantic by the application.

Both turns force a tool call. On the models tested, plain turns and
`output_type` turns were answered by the runtime's clarify message instead of
the model (see FINDINGS.md), and forced-tool turns were not.

The application, not the model, decides which duplicates are real: an issue
number the search tool never returned is dropped and reported.
"""

from __future__ import annotations

import argparse
import datetime
import json
import logging
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from openminion import Agent, ProviderError, TurnTimeoutError, tool

DEFAULT_REPO = "openminion/openminion"
MAX_SEARCHES = 4

# Filled by the tool; read by the application after the turns.
_state: dict = {"repo": DEFAULT_REPO, "calls": [], "seen": {}, "verdict": None, "verdict_error": None}


@tool(min_scope="READ_ONLY", idempotent=True)
def search_issues(query: str) -> str:
    """Search the repository's issues (open and closed) for a few keywords.

    Use 2 to 5 plain keywords, no quotes and no operators. Returns up to five
    matches, one per line, as `#number [state] title`.
    """

    if len(_state["calls"]) >= MAX_SEARCHES:
        return "search budget used up; answer with what you have"
    words = re.sub(r"[^\w\s.-]", " ", query).split()[:6]
    q = f"repo:{_state['repo']} is:issue " + " ".join(words)
    url = "https://api.github.com/search/issues?per_page=5&q=" + urllib.parse.quote(q)
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "repro-check",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        _state["calls"].append({"query": " ".join(words), "error": exc.code})
        return f"search failed with HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError) as exc:
        _state["calls"].append({"query": " ".join(words), "error": str(exc)})
        return "search failed: network error"

    lines = []
    for item in data.get("items", []):
        number = int(item["number"])
        title = str(item["title"])
        _state["seen"][number] = {
            "title": title,
            "state": item.get("state"),
            "url": item.get("html_url"),
        }
        lines.append(f"#{number} [{item.get('state')}] {title}")
    _state["calls"].append({"query": " ".join(words), "hits": len(lines)})
    return "\n".join(lines) if lines else "no matching issues"


class Duplicate(BaseModel):
    number: int = Field(description="Issue number exactly as the search returned it")
    why: str = Field(description="One sentence: what makes it the same problem")


class Verdict(BaseModel):
    has_steps: bool = Field(description="The draft has steps someone else can follow")
    has_expected: bool = Field(description="The draft says what should have happened")
    has_actual: bool = Field(description="The draft says what happened instead")
    has_evidence: bool = Field(description="The draft has a log line, output, screenshot or request id")
    has_version: bool = Field(description="The draft names the version and the platform")
    missing: list[str] = Field(description="Short phrases: what to add before filing")
    possible_duplicates: list[Duplicate]
    verdict: Literal["ready", "needs_work", "likely_duplicate"]
    next_step: str = Field(description="One sentence the reporter can act on")


@tool(min_scope="READ_ONLY", idempotent=True)
def submit_verdict(
    has_steps: bool,
    has_expected: bool,
    has_actual: bool,
    has_evidence: bool,
    has_version: bool,
    missing: list[str],
    duplicate_numbers: list[int],
    duplicate_reasons: list[str],
    verdict: str,
    next_step: str,
) -> str:
    """Record the pre-flight verdict for the draft bug report.

    has_steps: the draft has steps someone else can follow.
    has_expected: the draft says what should have happened.
    has_actual: the draft says what happened instead.
    has_evidence: the draft has a log line, output, screenshot or request id.
    has_version: the draft names the version and the platform.
    missing: short phrases, what to add before filing; empty if nothing.
    duplicate_numbers: issue numbers from the search that describe the same
    problem; empty if none.
    duplicate_reasons: one sentence per number, same order.
    verdict: exactly one of ready, needs_work, likely_duplicate.
    next_step: one sentence the reporter can act on.
    """

    reasons = list(duplicate_reasons) + [""] * len(duplicate_numbers)
    try:
        _state["verdict"] = Verdict(
            has_steps=has_steps,
            has_expected=has_expected,
            has_actual=has_actual,
            has_evidence=has_evidence,
            has_version=has_version,
            missing=missing,
            possible_duplicates=[
                Duplicate(number=number, why=reasons[index])
                for index, number in enumerate(duplicate_numbers)
            ],
            verdict=verdict.strip().lower(),
            next_step=next_step,
        )
    except ValidationError as exc:
        _state["verdict_error"] = str(exc)
        return "rejected: " + "; ".join(error["msg"] for error in exc.errors())
    return "verdict recorded"


SEARCH_INSTRUCTIONS = (
    "You pre-flight bug reports. Read the draft, then call search_issues with "
    "2 to 5 plain keywords taken from the draft. Search at most three times, "
    "with different keywords. Then list the issues that could be the same "
    "problem, by number, each with one sentence of reasoning. If none match, "
    "say so. Do not invent issue numbers."
)

VERDICT_INSTRUCTIONS = (
    "You pre-flight bug reports. Read the draft and the issues the search "
    "returned, then call submit_verdict exactly once. Judge only what the "
    "draft actually says. Use likely_duplicate only when an issue from the "
    "search describes the same problem; list only issue numbers that appear "
    "in the search results. After the tool call, repeat the verdict in one "
    "sentence."
)


# OpenMinion 0.1.25 adds a `task_update` argument to the model's first tool
# call. The runtime rejects it, and replaces the whole turn with a canned
# clarify message, in three cases seen here (FINDINGS.md):
#   - operation "start" without `objective` (optional in the schema);
#   - `user_quote` longer than 2048 characters (the model quotes the whole
#     user message);
#   - `user_quote` that is not an exact substring of the user message.
# So every user message starts with one fixed short line, and this sentence
# tells the model to quote exactly that line.
FIRST_LINE = "Pre-flight this draft bug report."
TASK_UPDATE_HINT = (
    " If your tool call carries a task_update: use operation start, set "
    f"user_quote to exactly '{FIRST_LINE}' and nothing else, and always "
    "include objective, one sentence restating the request."
)
CANNED_CLARIFY = "could not safely update the task conditions"
MAX_ATTEMPTS = 3


def run_turn(make_agent, message: str, *, session_id: str, timeout: int, done) -> tuple:
    """Run one forced-tool turn; retry in a fresh session if the runtime
    answered with its canned clarify message instead of running the tool.

    `done()` says whether the tool actually ran. Returns (result, attempts).
    """

    result = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        with make_agent(f"{session_id}-{attempt}") as agent:
            result = agent.run(message, timeout_seconds=timeout)
        if done() or CANNED_CLARIFY not in (result.text or ""):
            return result, attempt
    return result, MAX_ATTEMPTS


class VerdictNotSubmitted(RuntimeError):
    """The model finished the verdict turn without a valid submit_verdict call."""


def settle(verdict: Verdict, seen: dict) -> tuple[str, list[dict], list[int]]:
    """Apply the rules the application owns to the model's verdict.

    Returns (final verdict, confirmed duplicates, dropped issue numbers).

    - A duplicate counts only if the search tool returned that issue number.
    - likely_duplicate with no confirmed duplicate is downgraded.
    - ready with a failed core check (steps, expected, actual, evidence) is
      downgraded to needs_work.
    """

    confirmed, dropped = [], []
    for duplicate in verdict.possible_duplicates:
        hit = seen.get(duplicate.number)
        if hit:
            confirmed.append({"number": duplicate.number, "why": duplicate.why, **hit})
        else:
            dropped.append(duplicate.number)

    core_ok = all(
        (verdict.has_steps, verdict.has_expected, verdict.has_actual, verdict.has_evidence)
    )
    final = verdict.verdict
    if final == "likely_duplicate" and not confirmed:
        final = "ready" if core_ok and not verdict.missing else "needs_work"
    if final == "ready" and not core_ok:
        final = "needs_work"
    return final, confirmed, dropped


def check(draft: str, *, repo: str, agent_id: str | None, timeout: int, debug: bool = False) -> dict:
    _state.update(repo=repo, calls=[], seen={}, verdict=None, verdict_error=None)
    session_id = "repro-check-" + uuid.uuid4().hex[:12]
    request = f"{FIRST_LINE}\n\nRepository: {repo}\n\nDraft bug report:\n\n{draft}"

    search_turn, search_attempts = run_turn(
        lambda sid: Agent(
            agent_id=agent_id,
            instructions=SEARCH_INSTRUCTIONS + TASK_UPDATE_HINT,
            tools=[search_issues],
            forced_tools=["search_issues"],
            session_id=sid,
        ),
        request,
        session_id=session_id + "-search",
        timeout=timeout,
        done=lambda: bool(_state["calls"]),
    )

    if debug:
        print("--- search turn ---")
        print(search_turn.text)
        print("calls:", _state["calls"], "attempts:", search_attempts)

    # The verdict turn gets the draft and the search results again instead of
    # relying on session history, so it does not depend on what the first
    # session kept.
    found = "\n".join(
        f"#{number} [{hit['state']}] {hit['title']}"
        for number, hit in sorted(_state["seen"].items())
    )
    verdict_turn, verdict_attempts = run_turn(
        lambda sid: Agent(
            agent_id=agent_id,
            instructions=VERDICT_INSTRUCTIONS + TASK_UPDATE_HINT,
            tools=[submit_verdict],
            forced_tools=["submit_verdict"],
            session_id=sid,
        ),
        f"{request}\n\nIssues the search returned:\n{found or 'none'}",
        session_id=session_id + "-verdict",
        timeout=timeout,
        done=lambda: _state["verdict"] is not None,
    )

    verdict: Verdict | None = _state["verdict"]
    if verdict is None:
        raise VerdictNotSubmitted(_state["verdict_error"] or verdict_turn.text)
    final, confirmed, dropped = settle(verdict, _state["seen"])

    return {
        "repo": repo,
        "session_id": session_id,
        "verdict": final,
        "model_verdict": verdict.verdict,
        "checklist": {
            "steps": verdict.has_steps,
            "expected": verdict.has_expected,
            "actual": verdict.has_actual,
            "evidence": verdict.has_evidence,
            "version": verdict.has_version,
        },
        "missing": verdict.missing,
        "duplicates": confirmed,
        "dropped_unverified_issue_numbers": dropped,
        "next_step": verdict.next_step,
        "searches": _state["calls"],
        "attempts": {"search": search_attempts, "verdict": verdict_attempts},
        "search_turn_text": search_turn.text,
    }


def render(result: dict) -> str:
    marks = {True: "yes", False: "NO"}
    lines = [f"verdict: {result['verdict']}", "", "checklist:"]
    lines += [f"  {name:9} {marks[ok]}" for name, ok in result["checklist"].items()]
    if result["missing"]:
        lines += ["", "missing:"] + [f"  - {item}" for item in result["missing"]]
    lines += ["", f"searches: {len(result['searches'])}"]
    lines += [f"  - {call['query']!r}: {call.get('hits', call.get('error'))}" for call in result["searches"]]
    if result["duplicates"]:
        lines += ["", "possible duplicates (verified against the search results):"]
        lines += [f"  - #{d['number']} [{d['state']}] {d['title']}\n      {d['why']}\n      {d['url']}" for d in result["duplicates"]]
    else:
        lines += ["", "possible duplicates: none"]
    if result["dropped_unverified_issue_numbers"]:
        lines += ["", "dropped (the model named issues the search never returned): " + ", ".join(f"#{n}" for n in result["dropped_unverified_issue_numbers"])]
    attempts = result["attempts"]
    lines += ["", f"next step: {result['next_step']}"]
    lines += [f"turn attempts: search {attempts['search']}, verdict {attempts['verdict']}", f"session: {result['session_id']}"]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("draft", type=pathlib.Path, help="Path to the draft bug report")
    parser.add_argument("--repo", default=DEFAULT_REPO, help="owner/name on GitHub")
    parser.add_argument("--agent", default=None, help="Configured agent id")
    parser.add_argument("--timeout", type=int, default=120, help="Seconds per turn")
    parser.add_argument("--runs-dir", type=pathlib.Path, default=pathlib.Path("runs"))
    parser.add_argument("--verbose", action="store_true", help="Show runtime logs")
    parser.add_argument("--debug", action="store_true", help="Print the search turn before the verdict turn")
    args = parser.parse_args()

    if not args.verbose:
        logging.disable(logging.INFO)
    draft = args.draft.read_text(encoding="utf-8")
    if not draft.strip():
        print("the draft is empty")
        return 2

    try:
        result = check(draft, repo=args.repo, agent_id=args.agent, timeout=args.timeout, debug=args.debug)
    except ProviderError as exc:
        print(f"provider failed: {exc.code}: {exc.message}")
        return 1
    except TurnTimeoutError as exc:
        print(f"turn timed out: {exc}")
        return 3
    except VerdictNotSubmitted as exc:
        print(f"the model did not submit a valid verdict: {exc}")
        return 4

    print(render(result))
    args.runs_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = args.runs_dir / f"{stamp}-{args.draft.stem}.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"saved: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
