# Demo video script

Target length: 3 minutes. Screen recording of one terminal, 100 columns, with voice-over or captions. Every command below is in `demo/transcript.txt` with its real output.

Before recording: `cd` into the repository, shorten the prompt (`function prompt { "> " }` in PowerShell), set `GEMINI_API_KEY` in the environment before the recording starts, and run with the default log level so no request URLs are shown.

| # | Time | On screen | Said or captioned |
|---|---|---|---|
| 1 | 0:00–0:20 | Title card: `repro-check: pre-flight a bug report before you file it`. Then the hackathon's own request for bug reports with steps, expected, actual and evidence. | Cortensor Hackathon #5 asks builders to test OpenMinion and report what breaks. This agent checks a draft report before it is filed: is it complete, and has someone already reported it. |
| 2 | 0:20–0:50 | `type samples\report2.md` (scroll), then `python repro_check.py samples/report2.md`. Stop on `verdict: likely_duplicate` and the `#719` line. | This draft is a real bug I hit on the first day. I wrote it as a new report. The agent searched the repository, found issue 719, and told me to link to it. I did not file the duplicate. |
| 3 | 0:50–1:25 | `python repro\provider_503.py 503`, stop on `provider requests: 9`. Then `python repro_check.py samples/report3.md`, stop on the `#717` and `#759` lines. | My second finding: nine requests in under four seconds when the provider answers 503. I had searched by hand twice and found nothing. The agent's keywords matched few issues, so the tool added issues that match any of the keywords, and two of those already describe this retry schedule. I read them. They do. I did not file this one either. |
| 4 | 1:25–1:55 | `python repro\setup_config_path.py`, then `python repro_check.py samples/report4.md`. Stop on `verdict: ready`. | The third finding: setup writes the config into the current directory, and the documentation names the home directory. Five passages found in the draft, several searches, no duplicate. Ready to file. |
| 5 | 1:55–2:15 | `type samples\report5.md`, then `python repro_check.py samples/report5.md`. Stop on the checklist. | The same finding written carelessly. Each "yes" shows the passage the model copied from the draft, and the application checks that the passage is really there. A check without a passage is a "NO". |
| 6 | 2:15–2:35 | Editor: `repro_check.py`, the `Agent(...)` call with two tools and `forced_tools`, then `verify_quotes` and `settle`. | One turn, one OpenMinion `Agent`, two tools. The first call is forced to be the search, because the runtime attaches its own argument to the first tool call and small models fill it wrongly on a large tool. The model picks keywords and copies passages. The application verifies the passages and the issue numbers, and owns the final verdict. |
| 7 | 2:35–2:45 | `python -m pytest tests -q` → `31 passed`. | Thirty-one tests for the application's rules. No model, no network. |
| 8 | 2:45–3:00 | README section "What I learned", eight numbered points. End card: repository URL. | What I would change in the SDK is in the README, with the scripts that reproduce them. |

## Notes

- Scenes 2 to 5 show the model run live. A run takes 20 to 90 seconds on the free tier. Cut the waiting, and say on screen that the wait was cut.
- Record with the largest model available. On `gemini-3.1-flash-lite`, scene 5 came out `ready` in 2 of 4 runs (`FINDINGS.md`, 20:21 and 21:00). If that happens while recording, keep the take only if the caption says the verdict is wrong and why.
- If a run prints `turn attempts: main 2` or uses the fallback turn, keep it. The retry is part of what the README describes.
- Do not show `.openminion/agents.json`, environment variables, or a full local path.
