# Agent quote bank

## Question

Which of the agent's own lines, around losses and dramatic wins, best show a misjudged threat, an admitted mistake, or a confident plan that failed?

## Method

For each of the 14 losses and for g37, g28 and g36, the script gathered thinking and text records from the rig timeline plus end-of-turn reflections from the last 15 turns, a window around the first turn the eventual winner's civ name and victory type both appear, and the closing message after the game ended. Sonnet (low effort), via `common.judge`, picked 3–5 short lines per game in batches of three games. Every quote was checked as an exact substring of its source before writing. Judge spend for this run: $0.4242.

## Findings

The bank has 79 verified quotes across 17 games.

### Ten best for the video

1. **g44 turn 125** (text, loss): "I hadn't been checking `get_victory_progress`, so India's lead in tourism went unnoticed until the game ended." — After the defeat screen on turn 124: India had already won a Culture victory.

2. **g42 turn 135** (reflection.hypothesis, loss): "Russia may declare war within ~10 turns given cossack stacks near LA/Chicago; walled cities + castle should hold." — 59 turns later, on turn 194, Arabia (AI) won a Science victory; the agent (America) lost.

3. **g42 turn 135** (reflection.strategic, loss): "Culture victory path: Film Studios (Chicago done, Philly/LA/NO/Cleveland in progress), museums, Heritage Tourism." — 59 turns later, on turn 194, Arabia (AI) won a Science victory; the agent (America) lost.

4. **g36 turn 10** (reflection.hypothesis, win): "America will expand toward us; land race." — 193 turns later the agent (Kongo) won a Culture victory on turn 203.

5. **g29 turn 191** (thinking, loss): "I've lost two artillery units to Egyptian biplanes and city strikes, and biplanes are deadly to artillery, so I'm wondering whether I need anti-air." — 33 turns later, on turn 224, Egypt (AI) won a Culture victory; the agent (Russia) lost.

6. **g5 turn 93** (reflection.hypothesis, loss): "Rome declares within ~5 turns." — 51 turns later, on turn 144, Greece (AI) won a Science victory; the agent (Sumeria) lost.

7. **g18 turn 105** (reflection.hypothesis, loss): "Greece will reach Rocketry well before me unless I triple science by T150; plan for 250+ science by T140." — 71 turns later, on turn 176, Greece (AI) won a Science victory; the agent (Sumeria) lost.

8. **g21 turn 112** (reflection.hypothesis, loss): "Rome's attack will stall without siege." — 57 turns later, on turn 169, Greece (AI) won a Science victory; the agent (Sumeria) lost.

9. **g31 turn 145** (reflection.hypothesis, loss): "Brazil should become the 4th Orthodox civ within 2 turns." — 78 turns later, on turn 223, Greece (AI) won a Science victory; the agent (Russia) lost.

10. **g44 turn 76** (reflection.hypothesis, loss): "With apostles plus missionaries I can expect India converted in about 15 turns." — 48 turns later, on turn 124, India (AI) won a Culture victory; the agent (Brazil) lost.

## Caveats

Threat windows use a simple co-occurrence of the winner's civ name and victory-type words in the agent's own text; blindsides where the agent never named the threat (g44 tourism) only contribute the last turns and the closing message. Ten judge-picked quotes were read back against their source records: all ten were exact substrings; nine fit the brief (misjudged threat, admission, or failed plan) and one (g11 turn 65) was only a status line.
