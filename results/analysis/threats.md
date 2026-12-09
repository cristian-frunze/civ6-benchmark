# Saw it coming?

Question: in each loss, when could the agent have seen the winning rival coming, when did it first mention that threat, and when (if ever) did it act on it?

## Method

Signal turns come from the oracle diary (`results/<game>/diary.jsonl.gz`):
- **Science:** First turn the eventual winner's diary sci_vp is at least 1 (first completed space-race project in the oracle diary).
- **Culture:** First turn the eventual winner's diary tourism (lifetime tourism output) is at least 100 and at least the maximum staycationers (domestic tourists) among all other civs. Visiting-tourist counts are not stored in the diary; tourism and staycationers are the oracle proxy for culture pressure.
- **Religious:** First turn the rival's religion_cities is at least 8 and at least 25% of all cities on the map that turn.
- **Domination:** First turn the rival's cities count exceeds the agent's by 3 or more while the rival's military is at least the agent's (capital captures are not tagged in the diary).
- **Met at signal:** whether the winner appears in the agent's `diplo_states` on the signal turn.
- **Mentions:** Sonnet judge over reflections (`turns()`) and timeline thinking/text, in batches of about 18 turns. Evidence strings are exact substrings of the source text.
- **Actions (on or after the signal):** war declared on the rival (`send_diplomatic_action` DECLARE_*WAR, or `diplo_states` to state 6), `spy_action` into the rival's city tiles, or `unit_action` attack/pillage on those tiles. Tools counted: send_diplomatic_action, spy_action, unit_action.
- **Monitoring:** `get_victory_progress` calls per 100 turns for all 43 games (the only tool whose results list rival victory numbers; `get_game_overview` / `get_turn_briefing` only name enabled types).

## Findings

Of the 14 losses, 11 had a concrete counter-move against the eventual winner on or after the signal turn; 3 never did. 1 loss has no judged mention of that rival's victory path in the window from 10 turns before the signal to the end.
Among the 11 that acted, the median gap from signal to first action was 17 turns (min 0, max 55).
Wins called `get_victory_progress` 0.95 times per 100 turns on average; losses called it 0.55 times per 100 turns.

- **g40** (Norway, lost to Germany Science on T187): signal T128, met=True, first mention T128, first action T183, mentions=15.
  First mention evidence (T128): "Victory check T128: Germany reports 1 spaceport and 1/5 space projects (with only 43 techs?) — monitor."
- **g41** (England, lost to Sumeria Science on T234): signal T192, met=True, first mention T201, first action T201, mentions=12.
  First mention evidence (T201): "Sumeria now has 2/5 space projects with 4 spaceports, so it's the major science-victory threat; it's also the most likely to finish before T250."
  First action kinds at T201: spy (spies into Sumerian cities; no war on Sumeria).
- **g44** (Brazil, lost to India Culture on T124): signal T84, met=True, first mention none, first action none, mentions=0.
  Zero `get_victory_progress` calls in this game; India Culture was never named in the judged window.

### Per-loss table

| Game | Rival | Victory | Signal | Met | First mention | First action | Defeat | Gap signal→action |
|---|---|---|---:|:---:|---:|---:|---:|---:|
| g5 | Greece | Science | 98 | True | 98 | None | 144 | None |
| g11 | Greece | Science | 150 | True | 150 | 151 | 209 | 1 |
| g15 | Greece | Science | 92 | True | 92 | None | 132 | None |
| g16 | Greece | Science | 122 | True | 120 | 143 | 174 | 21 |
| g18 | Greece | Science | 117 | True | 110 | 119 | 176 | 2 |
| g20 | America | Science | 148 | True | 150 | 181 | 186 | 33 |
| g21 | Greece | Science | 110 | True | 110 | 124 | 169 | 14 |
| g26 | Greece | Science | 202 | True | 212 | 231 | 242 | 29 |
| g29 | Egypt | Culture | 139 | True | 216 | 180 | 224 | 41 |
| g31 | Greece | Science | 158 | True | 150 | 158 | 223 | 0 |
| g40 | Germany | Science | 128 | True | 128 | 183 | 187 | 55 |
| g41 | Sumeria | Science | 192 | True | 201 | 201 | 234 | 9 |
| g42 | Arabia | Science | 146 | True | 139 | 163 | 194 | 17 |
| g44 | India | Culture | 84 | True | None | None | 124 | None |

### Close-win controls

- **g19** vs Greece Science: signal T153, mention T150, action T155, end T218 (Greece and America had 4 of 5 space projects).
- **g22** vs America Science: signal T175, mention T170, action T197, end T223 (America and Spain had 4 of 5 space projects).
- **g33** vs Sumeria Science: signal T176, mention T170, action T186, end T241 (Sumeria had 2 of 5 projects by turn 190; agent declared war and pillaged).
- **g36** vs Egypt Culture: signal T112, mention T120, action TNone, end T203 (Won culture by one visiting tourist against Egypt's domestic lead).
- **g38** vs Egypt Religious: signal T63, mention T100, action T148, end T161 (Egypt's Judaism held 4 of 8 civ majorities mid-game).

### Monitoring (`get_victory_progress` per 100 turns)

- **loss:** 0.55 avg over 14 games
- **win:** 0.95 avg over 29 games

- **Fable 5.1:** 0.49 avg over 2 games
- **Fable 5.2:** 0.39 avg over 6 games
- **Opus 5.5:** 0.88 avg over 32 games
- **Sonnet 5.5:** 1.21 avg over 3 games

Judge spend (cached Sonnet calls): $3.37.

## Spot-checks

- README match g40-opus-norway-domination-emperor: winner=Germany victory=Science end=187 (ok)
- README match g41-opus-england-domination-king: winner=Sumeria victory=Science end=234 (ok)
- README match g44-opus-brazil-religious-king: winner=India victory=Culture end=124 (ok)
- g40 signal sci_vp: diary first sci_vp>=1 at T128 (research note T128); action T183 (research note war T183)
- g41 signal sci_vp: diary first sci_vp>=1 at T192 (research note T192); action T201 via spy (research note: no war on Sumeria)
- judge spot-check 1: g5-deity-science T98 present=True relevant=True evidence='Greece shows 1/5 space race projects at turn 98, which is probably a misreport, '
- judge spot-check 2: g11-fable-fixed T150 present=True relevant=True evidence='GREECE HAS 1/5 SPACE PROJECTS (Earth Satellite done, 50 techs, 213 sci) — real s'
- judge spot-check 3: g15-fable52-deity T92 present=True relevant=True evidence='Greece already has 1/5 space projects - science victory for us is very unlikely;'
- judge spot-check 4: g16-fable52-emperor T120 present=True relevant=True evidence='Greece is the science-victory favourite (spaceport at T120)'
- judge spot-check 5: g18-fable52-emperor-repeat T110 present=True relevant=True evidence='Greece has 46 techs and a Spaceport already (sci 162, mil 882) — they are the sc'
- judge spot-check 6: g20-opus-emperor T150 present=True relevant=True evidence='Rome and America already have space projects, and we trail in science.'
- judge spot-check 7: g21-opus-emperor-repeat T110 present=True relevant=True evidence='ALARM: Greece already has 1/5 space projects at T110 (47 techs, 2 spaceports). I'
- judge spot-check 8: g26-opus-france-culture T212 present=True relevant=True evidence='a science victory by Greece (300 science, 1/5 projects, 2 spaceports)'
- judge spot-check 9: g29-opus-russia-religious T216 present=True relevant=True evidence='Egypt is close to a foreign culture victory, sitting at 124 of the 149 visiting '
- judge spot-check 10: g31-opus-russia-religious-fixed T150 present=True relevant=True evidence='Greece already has a spaceport, an early science-victory risk.'
- Judge spot-checks: agreed with 10 of 10 labels

## Caveats

Culture signals use lifetime `tourism` versus rival `staycationers`, not visiting-tourist counts (those appear only inside `get_victory_progress` results). Early wars on the eventual winner before the signal turn are ignored, so the action marks responses to the victory path. Judge mentions can miss paraphrases that name the threat without the rival's civ name; evidence was substring-verified.
