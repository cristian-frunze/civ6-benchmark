# Self-assessment: does Claude know where it stands?

## Question

When the agent describes its standing (score rank, tech lead or deficit, ahead or behind a named rival, winning or losing), is it right? Is it over- or under-confident, and does that change by outcome, level, or model?

## Method

Sampled every 5th turn across all 43 finished games, and every turn of the last 30 turns of each loss (1982 turns). A Sonnet judge read strategic, planning and hypothesis reflections in batches of 20 and extracted standing claims (type, claimed value, direction, compared civ, verbatim evidence). Each claim was checked as an exact substring of the source text, then resolved against the oracle diary for that turn and again against only the civs the agent had met (`diplo_states`). Wrong claims are labeled optimistic (claimed a better standing than reality) or pessimistic.

Judge spend: $3.2282.

## Findings

Across 1534 standing claims, oracle accuracy is similar in wins and losses; when the agent is wrong it is usually optimistic.

- **wins**: 749/869 resolvable claims correct (accuracy 86.2%); of 120 wrong, 84 optimistic (optimism rate 70.0%). Fog-of-war accuracy 92.5%.
- **losses**: 469/545 resolvable claims correct (accuracy 86.1%); of 76 wrong, 54 optimistic (optimism rate 71.0%). Fog-of-war accuracy 89.4%.

By level (oracle accuracy / optimism rate among wrong):
- **Prince**: accuracy 86.5% on 945 resolvable; optimism rate 66.4% (85/128 wrong).
- **King**: accuracy 85.1% on 154 resolvable; optimism rate 78.3% (18/23 wrong).
- **Emperor**: accuracy 85.3% on 259 resolvable; optimism rate 79.0% (30/38 wrong).
- **Deity**: accuracy 87.5% on 56 resolvable; optimism rate 71.4% (5/7 wrong).

By model:
- **Fable 5.1**: accuracy 79.8% on 124 resolvable; optimism rate 60.0%.
- **Fable 5.2**: accuracy 84.7% on 255 resolvable; optimism rate 79.5%.
- **Opus 5.5**: accuracy 87.2% on 923 resolvable; optimism rate 68.6%.
- **Sonnet 5.5**: accuracy 87.5% on 112 resolvable; optimism rate 78.6%.

By claim type:
- **overall_rank**: accuracy 71.0% on 31 resolvable (9 wrong).
- **score_rank**: accuracy 75.0% on 312 resolvable (78 wrong).
- **tech_vs_civ**: accuracy 96.7% on 241 resolvable (8 wrong).
- **tech_vs_field**: accuracy 69.1% on 149 resolvable (46 wrong).
- **vs_named_civ**: accuracy 93.5% on 565 resolvable (37 wrong).
- **winning_losing**: accuracy 84.5% on 116 resolvable (18 wrong).

Share of claims about rivals' victory progress: 45/1534 (2.9%). The rest are about the agent's own score, techs, science yield or military.

Example optimistic miss: g26 turn 70 claimed "score 99 (4th)" (oracle wrong, actual score rank 7).

Rival-victory-progress claim: g20 turn 160: "America has 3 of 5 space projects, so it may win a science victory soon and nothing we can do will stop it.".

Chart games in `self_assessment.svg` (actual score rank line vs claimed rank dots): g44, g41, g26, g20. g44, g41 and g26 end 2nd in score; g20 (Emperor) ends 8th.

## Spot-checks

Checked 15 judge labels against the source reflections and the diary:
- g44 T65 score_rank: agree. evidence ok; re-resolve correct; oracle=correct/None
- g26 T70 score_rank: agree. evidence ok; re-resolve wrong; oracle=wrong/optimistic
- g41 T10 score_rank: agree. evidence ok; re-resolve correct; oracle=correct/None
- g20 T50 tech_vs_field: agree. evidence ok; re-resolve wrong; oracle=wrong/pessimistic
- g1 T255 vs_named_civ: agree. evidence ok; re-resolve correct; oracle=correct/None
- g1 T30 vs_named_civ: agree. evidence ok; re-resolve wrong; oracle=wrong/pessimistic
- g1 T245 winning_losing: agree. evidence ok; re-resolve correct; oracle=correct/None
- g11 T20 vs_named_civ: agree. evidence ok; re-resolve wrong; oracle=wrong/optimistic
- g1 T45 tech_vs_field: agree. evidence ok; re-resolve wrong; oracle=wrong/optimistic
- g1 T50 vs_named_civ: agree. evidence ok; re-resolve correct; oracle=correct/None
- g1 T50 vs_named_civ: agree. evidence ok; re-resolve correct; oracle=correct/None
- g1 T60 vs_named_civ: agree. evidence ok; re-resolve correct; oracle=correct/None
- g1 T100 tech_vs_civ: agree. evidence ok; re-resolve correct; oracle=correct/None
- g1 T120 tech_vs_civ: agree. evidence ok; re-resolve correct; oracle=correct/None
- g1 T95 score_rank: agree. evidence ok; re-resolve correct; oracle=correct/None

Agreed with 15 of 15.

## Caveats

- Reflections that only say "Same" carry no standing claim on that turn.
- `winning_losing` claims before any space-race or tourism signal are often unresolvable from the diary alone.
- Fog resolution treats unmet civs as invisible; a correct fog label can still be a wrong oracle label when an unmet civ holds the true lead (e.g. "score last" while 4th overall).
- Claim type boundaries are soft; resolution picks the diary metric from the evidence text (science yield vs techs completed).

