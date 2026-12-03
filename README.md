# repro-check

Pre-flight a bug report before you file it. Built with the OpenMinion 0.1 Python SDK for Cortensor Hackathon #5.

You give it a draft bug report. It searches the target repository's existing issues, checks the draft for the four things a maintainer needs (steps, expected, actual, evidence) plus version and platform, and prints one verdict: `ready`, `needs_work` or `likely_duplicate`.

The hackathon asks for bug reports with reproduction steps, expected and actual behaviour, and evidence. The OpenMinion repository had 215 open issues on 2026-12-03 (GitHub API). This tool is for the step before pressing "Submit new issue".

## What a run looks like

A draft about a bug I found while building this, written as if it were new (`samples/report2.md`). Run on 2026-12-03 18:42 JST, `gemini-3.5-flash-lite`:

```
verdict: likely_duplicate

checklist:
  steps     yes
  expected  yes
  actual    yes
  evidence  yes
  version   yes

searches: 1
  - 'task conditions objective start': 4

possible duplicates (verified against the search results):
  - #719 [open] An invalid optional task_update on a first turn ends it with "Please restate the current task"
      Issue #719 describes the same problem where an invalid optional task_update on a first turn ends it with 'Please restate the current task'.
      https://github.com/openminion/openminion/issues/719

next step: Link this report to issue #719 as a duplicate.
turn attempts: search 1, verdict 2
```

It was right: #719 has the same cause and the same proposed fix. I did not file the duplicate.

A draft with no "Expected" section (`samples/report1.md`), 18:41 JST:

```
verdict: needs_work

checklist:
  steps     yes
  expected  NO
  actual    yes
  evidence  yes
  version   yes

missing:
  - Expected behavior section describing what should happen instead of the failure summary

searches: 3
  - 'doctor check-turn retries 503': 0
  - 'doctor check-turn': 4
  - 'check-turn 503': 3

possible duplicates: none
```

Both outputs are saved as JSON in `runs/`.

## Setup

Python 3.11 or newer. Tested on Windows 11 with Python 3.14.3 and `openminion==0.1.25`.

```
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

Configure one model provider. I used the `gemini` preset with a free Google AI Studio key:

```
set GEMINI_API_KEY=...            # Linux/macOS: export GEMINI_API_KEY=...
openminion setup --provider gemini --model gemini-3.5-flash-lite --no-chat
openminion doctor --check-turn
```

`openminion setup --list-providers` lists the other presets. The configuration is written to `.openminion/agents.json` in the current directory.

## Run

```
python repro_check.py samples/report1.md
python repro_check.py my_draft.md --repo owner/name
python repro_check.py my_draft.md --debug      # print the search turn
```

Exit codes: 0 verdict printed, 1 provider error, 2 empty draft, 3 turn timeout, 4 the model never submitted a valid verdict.

The issue search uses the public GitHub search API without a token (10 requests per minute per IP). One run makes at most 4 searches.

## Tests

```
pip install pytest
python -m pytest tests -q
```

14 tests, no model and no network. They cover the rules the application owns.

## How it uses the OpenMinion SDK

Two turns, each a new `Agent` with one forced tool:

1. **Search turn.** `Agent(tools=[search_issues], forced_tools=["search_issues"])`. `search_issues` is an `@tool(min_scope="READ_ONLY", idempotent=True)` function. The model picks keywords from the draft and may search again with different ones.
2. **Verdict turn.** `Agent(tools=[submit_verdict], forced_tools=["submit_verdict"])`. The typed arguments of `submit_verdict` are the structured output. The tool validates them with Pydantic and answers `rejected: ...` if they are invalid.

`ProviderError` and `TurnTimeoutError` are caught and mapped to exit codes.

### What the model decides and what the application decides

The model reads the draft, chooses search keywords, and judges the checklist.

The application owns four rules (`settle` and `search_issues` in `repro_check.py`):

- A duplicate counts only if the search tool returned that issue number in this run. Other numbers are dropped and listed under "dropped".
- `likely_duplicate` with no confirmed duplicate is downgraded.
- `ready` with a failed core check is downgraded to `needs_work`.
- The search query is reduced to at most six plain words, and the repository filter is added by the application, so the model cannot search outside the target repository.

### Why forced tools and not `output_type`

On `gemini-3.5-flash-lite` and `gemini-2.5-flash`, plain turns and `output_type` turns ended with the runtime's canned reply "I could not safely update the task conditions" instead of a model answer. Forced-tool turns mostly did not. The runtime adds a `task_update` argument to the model's first tool call and rejects the turn when that argument is incomplete, too long, or not an exact quote of the user message; `FINDINGS.md` has the three cases with the exception text. The workaround in this repository has three parts: every user message starts with one fixed short line, the instructions tell the model to quote exactly that line and to include `objective`, and a turn is retried at most 3 times in a fresh session when the canned text comes back and the tool did not run.

## Building blocks tested

| Block | Used here | Result on 0.1.25 with the `gemini` preset |
|---|---|---|
| `openminion setup --provider ... --no-chat` | yes | Works. Writes to `./.openminion/agents.json`; getting-started.md says `~/.openminion/agents.json`. |
| `openminion doctor --check-turn` | yes | Works. Sends 9 requests in 3.6 seconds, with no growing delay, when the provider returns 503 (`repro/provider_503.py`, no real provider needed). |
| `Agent.run` with `@tool` and `forced_tools` | yes | Works. This is what the tool is built on. |
| `Agent.run`, plain turn | tested | First turn replaced by a canned clarify reply on both models that answered (upstream #719). |
| `output_type` structured output | tested | Same canned reply; in one run the JSON arrived with backslash-escaped quotes and failed validation. |
| Same `session_id` across two `Agent` objects | tested | The second agent did not recall the first turn in the one run I made. Not investigated. |
| Approvals, delegation, memory, streaming | no | Not tested. |
| Cortensor Portal / Router presets | no | Not tested. I had no Cortensor key. |

Scripts that reproduce the tested rows are in `repro/`. The raw log with times is `FINDINGS.md`.

## What I learned

1. **A rejected `task_update` should say why.** The runtime catches a `ValueError` and logs only `invalid_or_missing_update`. I had to wrap `resolve_entry_task_update` (`repro/why_rejected.py`) to see `A new task requires an objective`. Logging the exception text would have saved the investigation.
2. **`objective` is optional in the schema and required at run time.** `TaskContextUpdate.objective` defaults to `None`, and `updated_task_context` raises for `start` without it. Small models follow the schema and lose the turn. #719 proposes falling back to the verbatim objective on a fresh session. That matches what the runtime already does when the model sends no `task_update`.
3. **A canned clarify reply is returned as a normal completed run.** `Agent.run` returns it in `result.text` with no flag. An application has to compare strings to detect it. A field on `AgentRunResult` (for example the `reason_code` the runtime already has) would make this detectable.
4. **Forced tools are the reliable path on small models.** If you need structured output from a small model, typed tool arguments worked where `output_type` did not.
5. **The SDK examples assume a stronger model than a free tier offers.** `examples/sdk/sessions.py` and `structured_output.py` fail on the first turn with the two Gemini models I could reach for free. A note in the examples README about which models they were verified with would help.

## Limits

- The checklist judgement is the model's. The tool does not run the reproduction steps.
- Duplicate detection depends on keyword search. A duplicate described in different words can be missed.
- No follow-up questions in one session and no file writes. An earlier plan had a session follow-up and an approval-gated write; I cut both because second turns in a session were not reliable on the models I could use.
- Verified with one provider preset and two models.

## Files

- `repro_check.py`: the agent.
- `samples/`: three draft reports.
- `runs/`: JSON output of the two runs shown above.
- `repro/second_turn.py`, `repro/why_rejected.py`, `repro/provider_503.py`: reproduction scripts for the findings.
- `FINDINGS.md`: raw log of what was run and seen.
- `tests/test_rules.py`: tests.
