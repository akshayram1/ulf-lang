# Trial with real AI tools

29 December 2026. Eight fresh AI helpers (four Claude Sonnet, four Claude Haiku) each got a task, the ulf skill and the `ulf` command. They knew nothing else about ulf.
Every command was recorded, and a separate checker compared the finished code with answers written beforehand. So nothing here rests on what the AIs said about themselves.

## Results

| Task | Round 1 | Round 2, after the fixes |
|---|---|---|
| Split money, whole square root (Python) | all proved, no wrong answer in 901 calls | |
| Rate limiter, percent, longest run (JS), with **one rule wrong on purpose** | the AI did not bend the rule. It showed the input and asked | |
| Port 4 C functions to Python | all the same; 29 `ulf same` runs | all the same; 8 runs, by a smaller model |
| Parking fee (C#) inside a Node app | proved; no crash on bad input | proved; and the AI reported that the rules were loose |
| Find the bugs in two JS functions | | all found, no wrong answer in 120 calls |
| Tax and loan, **rules written by the AI** from plain words | | proved in one round, no wrong answer in 619 calls |

Nobody used `--no-verify`, changed the agreed copy, or called something proved that was not.

**The limit it showed.** The comment for the parking fee could be read in two ways. Both AIs chose a different reading than our checker, so 11 of about 440 fees differ
(1442 minutes: 2050 instead of 1800), and ulf said "proved" both times, because the rules allowed both. The AIs did ask about it.
A proof is only as good as its rules.

## What we fixed because of it

- ulf now says when rules allow several answers, and when even `return 0` would be proved.
- When the solver cannot decide, ulf runs the function on many inputs. So plain mistakes now come with an input that shows them.
- A loop that runs forever is reported with an input. Before, the only sign was `"ends": false`.
- Examples show what the function returned. Hints fit the problem instead of always talking about loops.
- `ulf same` can now prove `(a + b) % n` in Python against C code. It says when only overflow in the old function is in the way, and when the new one may never end.
- `--since` lists new rules. `ulf run` says when a file has nothing to run. `ulf same --json` stays JSON after a mistake.
- `verified` in the JSON was misread as "all proved". It is now `proofs_ran`, and `all_proved` is separate.

## Not shown by this trial

- Small tasks, one try each, only Claude models. That is a first look, not a measurement.
- Some problems remain: rules cannot speak about every item of a list, so "sorted" can only be assumed.
