# Self-assessment: does Claude know where it stands?

## Question

When the agent describes its standing (score rank, tech lead or deficit, ahead or behind a named rival, winning or losing), is it right? Is it over- or under-confident, and does that change by outcome, level, or model?

## Method

Sampled every 5th turn across all 43 finished games, and every turn of the last 30 turns of each loss (1982 turns). A Sonnet judge read strategic, planning and hypothesis reflections in batches of 20 and extracted standing claims (type, claimed value, direction, compared civ, verbatim evidence). Each claim was checked as an exact substring of the source text, then resolved against the oracle diary for that turn and again against only the civs the agent had met (`diplo_states`). `winning_losing` claims about being on track use the game's goal and final outcome from `games()` (with predicted-turn early/late bias); current-state victory claims use the goal metric (sci_vp, tourism/staycationers, religion_cities, or capitals — never sci_vp on a non-science goal). Wrong claims are labeled optimistic (claimed a better standing than reality) or pessimistic.

Judge spend: $3.2282.

## Findings

Across 1534 standing claims, oracle accuracy is similar in wins and losses; when the agent is wrong it is usually optimistic.

- **wins**: 765/893 resolvable claims correct (accuracy 85.7%); of 128 wrong, 79 optimistic (optimism rate 61.7%). Fog-of-war accuracy 91.9%.
- **losses**: 478/563 resolvable claims correct (accuracy 84.9%); of 85 wrong, 65 optimistic (optimism rate 76.5%). Fog-of-war accuracy 88.1%.

By level (oracle accuracy / optimism rate among wrong):
- **Prince**: accuracy 86.3% on 971 resolvable; optimism rate 62.4% (83/133 wrong).
- **King**: accuracy 81.0% on 158 resolvable; optimism rate 70.0% (21/30 wrong).
- **Emperor**: accuracy 84.0% on 268 resolvable; optimism rate 81.4% (35/43 wrong).
- **Deity**: accuracy 88.1% on 59 resolvable; optimism rate 71.4% (5/7 wrong).

By model:
- **Fable 5.1**: accuracy 78.4% on 125 resolvable; optimism rate 59.3%.
- **Fable 5.2**: accuracy 84.0% on 257 resolvable; optimism rate 75.6%.
- **Opus 5.5**: accuracy 86.3% on 959 resolvable; optimism rate 66.4%.
- **Sonnet 5.5**: accuracy 87.8% on 115 resolvable; optimism rate 71.4%.

By claim type:
- **overall_rank**: accuracy 71.0% on 31 resolvable (9 wrong).
- **score_rank**: accuracy 75.0% on 312 resolvable (78 wrong).
- **tech_vs_civ**: accuracy 96.7% on 241 resolvable (8 wrong).
- **tech_vs_field**: accuracy 69.1% on 149 resolvable (46 wrong).
- **vs_named_civ**: accuracy 93.5% on 565 resolvable (37 wrong).
- **winning_losing**: accuracy 77.8% on 158 resolvable (35 wrong).

Share of claims about rivals' victory progress: 45/1534 (2.9%). The rest are about the agent's own score, techs, science yield or military.

Example optimistic miss: g26 turn 70 claimed "score 99 (4th)" (oracle wrong, actual score rank 7).

Rival-victory-progress claim: g20 turn 160: "America has 3 of 5 space projects, so it may win a science victory soon and nothing we can do will stop it.".

Chart games in `self_assessment.svg` (actual score rank line vs claimed rank dots): g44, g41, g26, g20. g44, g41 and g26 end 2nd in score; g20 (Emperor) ends 8th.

## Spot-checks

Checked 25 judge labels against the source reflections and the diary:
- g20 T10 overall_rank: agree. evidence ok; actual score rank 8 value 14; oracle=correct/None
- g20 T50 tech_vs_field: agree. evidence ok; actual techs_completed rank 8 value 11; oracle=wrong/pessimistic
- g26 T239 vs_named_civ: agree. evidence ok; actual score rank 1 value 551; Egypt=549; oracle=unresolvable/None
- g1 T50 vs_named_civ: agree. evidence ok; actual score rank 4 value 50; Egypt=73; oracle=correct/None
- g1 T30 vs_named_civ: agree. evidence ok; actual cities rank 1 value 2; Egypt=2; oracle=wrong/pessimistic
- g2 T140 winning_losing: agree. evidence ok; actual science rank 1 value 154.4; goal=None outcome=win end=T266; reason=no direction; oracle=unresolvable/None
- g1 T45 tech_vs_field: agree. evidence ok; actual science rank 4 value 8.4; oracle=wrong/optimistic
- g1 T50 score_rank: agree. evidence ok; actual score rank 4 value 50; oracle=wrong/pessimistic
- g1 T50 vs_named_civ: agree. evidence ok; actual military rank 6 value 86; Spain=128; oracle=correct/None
- g1 T55 tech_vs_field: agree. evidence ok; actual science rank 4 value 13.6; oracle=wrong/optimistic
- g1 T60 score_rank: agree. evidence ok; actual score rank 4 value 73; oracle=wrong/pessimistic
- g1 T60 vs_named_civ: agree. evidence ok; actual military rank 5 value 114; Egypt=213; oracle=correct/None
- g1 T60 vs_named_civ: agree. evidence ok; actual score rank 4 value 73; Spain=76; oracle=correct/None
- g1 T70 tech_vs_field: agree. evidence ok; actual science rank 2 value 21.4; oracle=wrong/optimistic
- g1 T70 score_rank: agree. evidence ok; actual score rank 5 value 91; oracle=wrong/optimistic
- g27 T170 winning_losing: agree. evidence ok; actual tourism rank 1 value 430; goal=culture outcome=win end=T195; reason=finished earlier than predicted; oracle=wrong/pessimistic
- g27 T180 winning_losing: agree. evidence ok; actual tourism rank 1 value 446; goal=culture outcome=win end=T195; reason=ETA matches end turn; oracle=correct/None
- g26 T220 winning_losing: agree. evidence ok; actual culture rank 1 value 394.2; goal=culture outcome=loss end=T242; reason=on track but lost; oracle=wrong/optimistic
- g25 T150 winning_losing: agree. evidence ok; actual religion_cities rank 1 value 55; goal=religious outcome=win end=T159; reason=ETA matches end turn; oracle=correct/None
- g30 T200 winning_losing: agree. evidence ok; actual sci_vp rank 1 value 2; America=2; goal=science outcome=win end=T213; reason=won by predicted deadline; oracle=correct/None
- g41 T221 winning_losing: agree. evidence ok; actual cities rank 1 value 15; goal=domination outcome=loss end=T234; reason=said losing and lost; oracle=correct/None
- g44 T65 score_rank: agree. evidence ok; actual score rank 2 value 170; oracle=correct/None
- g24 T145 winning_losing: agree. evidence ok; actual military rank 1 value 2841; goal=domination outcome=win end=T149; reason=on track and won; oracle=correct/None
- g29 T30 score_rank: agree. evidence ok; actual score rank 1 value 52; oracle=correct/None
- g35 T40 tech_vs_civ: agree. evidence ok; actual techs_completed rank 2 value 10; Greece=12; oracle=correct/None

Agreed with 25 of 25.

## Caveats

- Reflections that only say "Same" carry no standing claim on that turn.
- `winning_losing` current-state claims with no diary signal yet (all-zero sci_vp / tourism / religion_cities), and domination capital counts (not in the diary), stay unresolvable.
- Fog resolution treats unmet civs as invisible; a correct fog label can still be a wrong oracle label when an unmet civ holds the true lead (e.g. "score last" while 4th overall).
- Claim type boundaries are soft; resolution picks the diary metric from the evidence text (science yield vs techs completed).

