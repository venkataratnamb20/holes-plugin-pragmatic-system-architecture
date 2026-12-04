# Facilitation pitfalls and remedies

The book frames these as discovery and workshop failures. The "signals" column adds what
to look for in a repo or in the written artifacts.

| # | Pitfall | Signals | Remedy |
|---|---|---|---|
| 1 | Skipping discovery ("the requirements are complete") — where most legacy problems start | no `docs/architecture/domain/` outputs, glossary or hot-spot list; first commits are framework scaffolding without domain words | walk the processes yourself: kickoff, then workshops |
| 2 | Learning the domain from documents only | requirement spreadsheets but no workshop notes; module names differ from stakeholder language | talk to experts directly |
| 3 | "Build a copy of app X" as the whole brief | README or brief saying "clone of…" with no problem statement | Why → What → How questions |
| 4 | No validated demand | case profile without named interested customers | record demand as a key fact; absence is a hot spot |
| 5 | Closed kickoff questions | yes/no answers, no root causes | open questions, 5 Whys |
| 6 | Technical events on the board | event names with click, button, API, request sent, endpoint, export, PDF, DB, row; `ButtonClicked`-style event classes in code | remove them; keep only business facts |
| 7 | Commands posing as events | imperative or present-tense names ("Schedule appointment"), `ScheduleAppointmentEvent` classes | rename to a past-tense fact |
| 8 | Blind deduplication | identical notes merged without asking | ask the authors; keep both when they belong to different operations |
| 9 | Arguing to resolution in the session | energy drops, one debate eats a block | red hot spot, move on |
| 10 | Empty wall in the first hour | few notes after 30 minutes | give concrete examples; next time fix the invite list (wrong people) or the scope |
| 11 | Too many or disengaged participants; seated room | a few people do all the modelling | fewer than 10, no chairs, do not re-invite non-participants |
| 12 | Marathon sessions | one 6-hour block | 60- or 30-minute blocks, 5-minute breaks, 15-minute buffer |
| 13 | Too many processes in flight | tracker shows more than 5 processes in progress | WIP limit 3–5 |
| 14 | Stopping at the snake | ordered events, no pivotal marks, no lanes | pivotal events, then cohesive named lanes |
| 15 | Low-cohesion groups | scheduling lane also issues prescriptions; in code, technical top-level folders or a capability folder importing another capability's vocabulary | regroup by business capability |
| 16 | Personal names as actors | actor labels such as first names | use roles |
| 17 | Negative paths cluttering an overview story | coarse story with "if / fails / not / rejected / error" sentences | annotation + separate story |
| 18 | Coarse story missing whole areas | kickoff process with no matching lane or group | coverage check, finer detail, more questions |
| 19 | Solo modeller with several storytellers | modeller cannot listen, draw and ask at once | a co-modeller draws |
| 20 | Treating to-be as settled | to-be board used as a specification | label it provisional |
| 21 | E-mailed homework | pre-reading of stories not read | 10–15 minute in-room review at the start |
| 22 | Editing the coarse story for the in-depth pass | slow session, overview lost | redraw beside it |
| 23 | Knowledge left on the wall | no photos or text boards in the repo | commit after every session |
| 24 | Command echoes event | "Prepare treatment plan" → "Treatment plan prepared" | name the real activity; drop redundant events |
| 25 | A separate domain kept inside the workshop | one lane holds far more events or processes than the rest | pause it; plan separate workshops with its own experts |

## Remote-specific traps

- Silent participants behind cameras: call on people by role, use short individual
  brainstorm rounds before merging.
- Board chaos: prepare the legend, one example lane and a long canvas before the call.
- Fatigue: prefer 6 × (30 + 5) blocks remotely.
- Tool friction: run a five-minute tool tour during the warm-up.

## Facilitator stance

- You ask questions, park conflicts and keep everyone engaged; you do not win debates.
- Domain experts are often non-technical: avoid technical vocabulary on the wall.
- Adapt the techniques to your context; the book's own lesson is to listen to others but
  find your own path.
