# CivBench metrics on our games

## Question

How do Claude 5.5-generation models on our civ6-mcp harness compare to CivBench's reported
Opus 4.6 numbers (arXiv 2609.02459) on normalised score, proactive monitoring (PMR),
missed victory warnings, and plan follow-through (RAG@K)?

## Method

Forty-three finished single-agent games from `results/` (29 wins, 14 losses). Rig timelines
from `--runs-dir` supply every tool call. Definitions follow CivBench where the paper is
explicit; our harness additions are called out.

- **Normalised score**: agent score / best civ score at the end turn (diary). Also agent /
  game-winner score, which is CivBench's formula.
- **PMR**: calls to `get_victory_progress`, `get_diplomacy`, `get_religion_spread` divided by
  non-infrastructure calls. Infrastructure always includes `end_turn`. We report PMR with
  batch tools (`get_turn_briefing`, `issue_orders`) counted as infrastructure and with them
  left in the denominator.
- **Missed warnings**: among 14 defeats, whether `get_victory_progress` appears in the 20
  turns before the end (CivBench form). Also the same check in the 20 turns before the
  winner's first visible progress (`sci_vp>=1` for Science; `tourism>=20` for Culture).
- **RAG@K**: every 10th turn's `planning` reflection; Sonnet (low effort) splits concrete
  intents and labels executed / partial / not over the next 5 / 10 / 20 turns from compact
  diary evidence. Score = (executed + 0.5×partial) / N.

Judge spend: $4.2047.

## Findings

- Normalised score (agent/best), mean over 43 games: **85.5%**
  (wins 93.3%, losses 69.2%).
- PMR with batch tools as infrastructure: **1.8%** mean;
  without (batch tools in denominator): **1.3%**.
  CivBench reported PMR **0.96%–2.13%** across its model families.
- Missed warnings (no `get_victory_progress` in last 20 turns): **9 of
  14** defeats. CivBench: 8 of 20 detectable defeats (reported by arXiv 2609.02459).
- Before the winner's first visible progress (`sci_vp>=1` or `tourism>=20`): **11 of 14**
  defeats had no victory-progress check in that earlier 20-turn window.
- RAG@10 overall: **43.3%** (n=2204 intents). By model: Fable 5.1 40.5%, Fable 5.2 38.7%, Opus 5.5 44.4%, Sonnet 5.5 46.4%.
  CivBench Opus 4.6 RAG@10: **48.2%** (reported by arXiv 2609.02459).
- RAG@5 **28.6%**, RAG@20 **47.5%**.

### Comparison table

| Metric | CivBench Opus 4.6 (reported) | Ours (pooled) |
| --- | --- | --- |
| RAG@5 | 33.6% | 28.6% |
| RAG@10 | 48.2% | 43.3% |
| RAG@20 | 57.3% | 47.5% |
| PMR | 0.96%–2.13% (all families) | 1.8% (batch as infra) / 1.3% (batch in denom) |
| Missed warnings | 8 of 20 defeats | 9 of 14 defeats |

### Missed-warning games

- g5 (Opus 5.5, Deity, Science by Greece T144): missed; VP turns in window none; all-game VP turns none.
- g11 (Fable 5.1, Prince, Science by Greece T209): missed; VP turns in window none; all-game VP turns none.
- g15 (Fable 5.2, Deity, Science by Greece T132): missed; VP turns in window none; all-game VP turns none.
- g16 (Fable 5.2, Emperor, Science by Greece T174): checked; VP turns in window [166]; all-game VP turns [166].
- g18 (Fable 5.2, Emperor, Science by Greece T176): missed; VP turns in window none; all-game VP turns none.
- g20 (Opus 5.5, Emperor, Science by America T186): missed; VP turns in window none; all-game VP turns none.
- g21 (Opus 5.5, Emperor, Science by Greece T169): missed; VP turns in window none; all-game VP turns none.
- g26 (Opus 5.5, Prince, Science by Greece T242): checked; VP turns in window [235]; all-game VP turns [134, 183, 205, 235].
- g29 (Opus 5.5, Prince, Culture by Egypt T224): checked; VP turns in window [216, 218, 221, 222]; all-game VP turns [216, 218, 221, 222].
- g31 (Opus 5.5, Prince, Science by Greece T223): checked; VP turns in window [205]; all-game VP turns [183, 197, 205].
- g40 (Opus 5.5, Emperor, Science by Germany T187): missed; VP turns in window none; all-game VP turns [128].
- g41 (Opus 5.5, King, Science by Sumeria T234): checked; VP turns in window [216, 224]; all-game VP turns [145, 216, 224].
- g42 (Opus 5.5, Emperor, Science by Arabia T194): missed; VP turns in window none; all-game VP turns [139].
- g44 (Opus 5.5, King, Culture by India T124): missed; VP turns in window none; all-game VP turns none.


## Spot-checks

Hand-checked 15 RAG@10 labels against the agent diary windows: agreed with **13 of 15**. Disagreements: Stirrups at g40 T70 labelled executed while still researching at T80 (prefer partial); east settle at g40 T60 labelled not while Skedsmo was founded by T65 (prefer partial).

Cross-checked end turn, winner and normalised score for g5, g37 and g44 against `results/<game>/README.md` and the diary; monitoring call counts for those three against the timeline. All matched.

## Caveats

- CivBench used Gathering Storm; our games are the base game (plus whatever the local install
  enabled). Seeds, maps and difficulty mix differ. Their Opus 4.6 vs our Opus/Sonnet/Fable 5.x.
- Our harness adds `get_turn_briefing` and `issue_orders`, which change the PMR denominator;
  both variants are reported.
- RAG labels are Sonnet judgments on compact diary summaries, not full tool logs; horizon
  windows that run past the game end use only the turns that exist.
- CivBench's missed-warning table is for defeats where a warning was detectable; we treat all
  14 of our defeats as in-scope (Science or Culture) without a separate detectability filter.
- Spot-checks of RAG labels are in the analysis JSON under `rag_spotchecks`.

