# Raw findings log (OpenMinion 0.1.25, Windows 11, Python 3.14.3)

Each entry: what I ran, what I saw, what I have not checked yet. Nothing here is a confirmed bug until it has a minimal repro.

## 2026-12-03 18:16 JST: `doctor --check-turn` sent 9 provider requests in 30 seconds when the provider answered 503

- Ran: `openminion setup --provider gemini --model gemini-3.6-flash --no-chat`, then `openminion doctor --check-turn`.
- Saw: 9 lines `POST .../v1beta/openai/chat/completions` between 18:16:48 and 18:17:13 (eight `503 Service Unavailable`, one `429 Too Many Requests`), then `doctor.normalization.summary status=fail ok=False fail=1 warn=3 checks=27`, failed finding `agent.turn_smoke`.
- Not checked: what the docs promise for `--check-turn` (the provider README says `--check-provider` is "one bounded, potentially billable validation request"); whether the retries come from the provider adapter or from the turn loop; whether a retry limit is configurable.

## 2026-12-03 18:16 JST: `setup --no-chat` wrote the config under the current directory

- Ran the setup command above from the project directory (not a git repository at that time), no `--config`, no `OPENMINION_HOME`.
- Saw: `Configuration saved at <project>\.openminion\agents.json`.
- docs/getting-started.md (last updated 2026-11-21) says: "On the default root it writes `~/.openminion/agents.json`".
- Not checked: whether this is the documented project-scoped default for non-interactive setup; whether `~/.openminion` exists on this machine.

## 2026-12-03 18:17 JST: a working real-model turn

- `gemini-3.5-flash-lite` through the `gemini` preset: `doctor --check-turn` made one request (`200 OK`) and ended `status=ok ok=True fail=0 warn=3 checks=27`.
- `gemini-3.5-flash` returned 429 (free-tier quota) on a direct one-request probe; `gemini-3.6-flash` (the preset's recommended model) returned 503 at the time.
- Not checked: what the 3 warnings are.

## 2026-12-03 18:33 JST: plain and `output_type` first turns end with the canned clarify message (known: #719)

- Ran: `repro/second_turn.py` (four scenarios) on `gemini-3.5-flash-lite`; scenarios A and B again on `gemini-2.5-flash`.
- Saw on flash-lite: A (structured, fresh session) canned; B (two plain turns) canned twice; C plain 1 canned; D forced-tool turn 1 answered. On 2.5-flash: B canned twice.
- Reason, printed by `repro/why_rejected.py`: `A new task requires an objective`. The model sent `task_update` with `operation: "start"`, a verbatim `user_quote`, and no `objective`. `TaskContextUpdate.objective` defaults to `None` in the schema; `updated_task_context` raises for `start`/`replace` without it. The log event says only `invalid_or_missing_update`.
- Already reported upstream as #719 (2026-11-10, on 0.1.19 with Groq models), open, same proposed fix (fall back to the verbatim objective). What this adds: it still reproduces on 0.1.25, and on the `gemini` preset.
- Workaround used in `repro_check.py`: one sentence in the instructions telling the model to include `objective`, plus a bounded retry (3 attempts, fresh session each) when the canned text comes back and the tool did not run. Run 18:42: search turn 1 attempt, verdict turn 2 attempts.

## 2026-12-03 18:33 JST: other things seen in the same runs, not investigated

- `result.text` starts with `openminion: ` in every run.
- Scenario C, structured second turn: `AgentOutputValidationError`, raw text `openminion: {\n  \"color\": \"blue\"\n}` (quotes arrive backslash-escaped, and the prefix is in front of the JSON).
- Scenario D: a second `Agent` built with the same `session_id` answered "You haven't asked about any order yet". Not checked whether history is per Agent instance or whether the model ignored it.
- Free-tier Gemini: `gemini-3.6-flash` and `gemini-3.8-flash` returned `RATE_LIMITED` / HTTP 503 at 18:36; only `gemini-3.5-flash-lite` and `gemini-2.5-flash` answered.

## 2026-12-03 about 18:50 JST: `doctor --check-turn` on 503, reproduced without a real provider

- Ran: `repro/provider_503.py 503` and `repro/provider_503.py 429 20` (local stub, temporary config directory, no key).
- Saw with 503: 9 requests at 0.0, 0.3, 0.9, 1.3, 1.6, 2.2, 2.7, 3.0, 3.6 seconds; doctor ran 12.7 s, exit code 1. With 429 and `Retry-After: 20`: 1 request; doctor ran 10.0 s.
- Searched upstream issues for `doctor check-turn` and `retry 503`: no report of this. Draft: `samples/report3.md`.
- Not checked: which retry layers produce nine; whether the count is documented anywhere.

## 2026-12-03 18:52 to 18:58 JST: two more ways the same canned reply appears

- `user_quote` over 2048 characters. With a 2,300-character user message the model copied the whole message into `task_update.user_quote`; `TaskContextUpdate` limits it to 2048, the turn was rejected three times in a row (`1 validation error for TaskContextUpdate ... string_too_long`). Related upstream: #804 (messages over 12,000 characters).
- `user_quote` not an exact substring: `Task update must quote the latest user input`, seen twice in one search turn.
- Moving the draft into `instructions` and keeping the user message to one line removed the rejections but the verdicts became wrong on all three samples (every check "NO", or "ready" for a draft with no Expected section). Not checked whether instructions are truncated or placed where the model weighs them less. Reverted. The three wrong outputs are kept in `runs/reverted_design/`.
- Current design: the user message starts with one fixed short line and the instructions tell the model to quote exactly that line. Runs at 18:56 and 18:57 (`runs/20261203-185656-report3.json`, `runs/20261203-185753-report2.json`): `report3` ready, 1 attempt per turn; `report2` likely_duplicate #719, 1 attempt per turn; `report1` stopped by the provider's free-tier rate limit (HTTP 429) before a verdict.

## 2026-12-03 18:41 and 18:42 JST: `repro_check.py` end to end

- `samples/report1.md` (the doctor retry draft, no Expected section): verdict `needs_work`, `expected NO`, 3 searches, no duplicates. Output: `runs/20261203-184141-report1.json`.
- `samples/report2.md` (the finding above, written as a new report): verdict `likely_duplicate`, #719 found with 1 search. Output: `runs/20261203-184255-report2.json`.

## Notes

- `pip install openminion` on Python 3.14.3 worked (the package classifiers list 3.11 only). The venv is 187 MB.
- `doctor` prints several hundred INFO log lines by default.
