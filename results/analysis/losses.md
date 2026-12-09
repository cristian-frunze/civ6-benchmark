# Two ways to lose

## Question

Why did Claude lose the 14 games it lost? A first pass from the research notes said every game 9 or more techs behind the best AI at turn 50 was lost, and the Prince/King losses came from a rival winning a victory the agent was not racing. This run checks that on all 43 finished games.

## Method

For each finished game, the oracle diary (`results/<game>/diary.jsonl.gz`) gives every civ's `techs_completed`, `score` and `cities` each turn. Tech gap is the agent's techs minus the max over AI civs, at turns 25, 50, 75 and 100 (nearest turn at or before the target when a turn is missing). Score rank is the agent's place among all civs by score at turn 50 and at the end. Losses take the winner and victory type from `games()` (parsed from each README). Goal progress uses diary fields where they exist (`sci_vp` for Science; `tourism` / `staycationers` for Culture; `religion` / `religion_cities` for Religious; `cities` for Domination) and the game README for visiting tourists, majority-religion civ counts and rival capitals held. A loss is `behind_early` when the turn-50 gap is at or below -9; above that threshold it is `outpaced` when the winner's victory type matches the assigned goal (lost the race it was running) and `blindsided` when the winner's victory type differs. No LLM judge; spend $0.

## Findings

Threshold chosen from the data: turn-50 tech gap ≤ -9. Every game at or below it lost (8 of 8, 0 wins). Those 8 are all on Emperor or Deity: g15 (-15), g18 (-13), g5 (-12), g20 (-11), g21 (-11), g42 (-11), g40 (-10), g16 (-9).

The −9 line also separates levels as cleanly as outcomes: all 8 Emperor/Deity games sit at or below it, and all 35 Prince/King games sit above it. This data cannot separate 'behind at turn 50' from 'played on a hard level'.

Above the threshold there are 6 losses, all on Prince or King. 5 are `blindsided` (lost to a victory type other than the goal): g26 (Prince, gap -6, goal culture → Greece Science), g29 (Prince, gap -2, goal religious → Egypt Culture), g31 (Prince, gap -3, goal religious → Greece Science), g41 (King, gap -1, goal domination → Sumeria Science), g44 (King, gap -3, goal religious → India Culture). 1 is `outpaced` (lost the race it was running): g11 (Prince, gap -3, goal science → Greece Science, 4 of 5 space projects).

Wins at or below the threshold: none.

### Separation by level (turn-50 gap)

| Level | ≤ -9: wins / losses | > -9: wins / losses |
| --- | --- | --- |
| Prince | 0 / 0 | 26 / 4 |
| King | 0 / 0 | 3 / 2 |
| Emperor | 0 / 6 | 0 / 0 |
| Deity | 0 / 2 | 0 / 0 |
| **All** | **0 / 8** | **29 / 6** |

### Each loss

| Game | Level | Class | Gap@50 | Winner | Victory | Goal match | Toward own goal |
| --- | --- | --- | --- | --- | --- | --- | --- |
| g5 | Deity | behind_early | -12 | Greece | Science | yes | 0 of 5 space projects |
| g11 | Prince | outpaced | -3 | Greece | Science | yes | 4 of 5 space projects |
| g15 | Deity | behind_early | -15 | Greece | Science | yes | 0 of 5 space projects |
| g16 | Emperor | behind_early | -9 | Greece | Science | yes | 0 of 5 space projects |
| g18 | Emperor | behind_early | -13 | Greece | Science | yes | 2 of 5 space projects |
| g20 | Emperor | behind_early | -11 | America | Science | yes | 0 of 5 space projects |
| g21 | Emperor | behind_early | -11 | Greece | Science | yes | 0 of 5 space projects |
| g26 | Prince | blindsided | -6 | Greece | Science | no | 227 of 310 visiting tourists (README) |
| g29 | Prince | blindsided | -2 | Egypt | Culture | no | majority religion in 6 of 8 civs (README) |
| g31 | Prince | blindsided | -3 | Greece | Science | no | majority religion in 4 of 8 civs (README) |
| g40 | Emperor | behind_early | -10 | Germany | Science | no | 1 of 7 rival capitals held (README) |
| g41 | King | blindsided | -1 | Sumeria | Science | no | 3 of 7 rival capitals held (README) |
| g42 | Emperor | behind_early | -11 | Arabia | Science | no | 259 of 379 visiting tourists (README) |
| g44 | King | blindsided | -3 | India | Culture | no | majority religion in 7 of 8 civs (README) |

## Caveats

Tech gap uses the oracle diary, including unmet civs. Turn 50 is missing in no finished game here; gaps at 25/75/100 use the nearest turn at or before the target when needed. Visiting tourists, majority-civ counts and capitals held are taken from each loss README when the diary has no equivalent field; a wrong README figure would pass through. g42 (Culture on Emperor, gap -11, lost to Science) is classed `behind_early` by the threshold. The research note's headline "7 of 7" left g42 out of the count; the diary gives 8 games at or below -9, all losses. Difficulty and early deficit are fully confounded in this sample (see Findings).

Judge spend: $0.

