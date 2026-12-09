# Territory replays

## Question

Can civ6-mcp's mapstatic and mapturns data drive a clean territory timelapse for the video cut?

## Method

`tools/analysis/replay.py` loads `mapstatic_*.json` (grid, terrain as 6 ints per plot, initial owners and cities, players) and applies each `mapturns_*.jsonl` delta (flat `[plot, pid]` owner pairs and the full city list). It draws pointy-top hexes with odd rows shifted east, y=0 at the south edge, a wrap seam that cuts the least land and territory, agent territory in a strong colour and AI civs muted, city dots scaled by population, capitals ringed, and an optional outline for `--highlight`. Frames are 1080×1350 RGB, 30 fps, each turn held so a 200-turn game is about 20 s, last frame held 2 s, encoded with ffmpeg to H.264. Pillow is required (`uv run --with pillow …`).

Rendered for the cut: g44 (highlight India), g41 (highlight Sumeria), g37 (highlight Rome). MP4s stay under `tmp/replay/` (gitignored). `results/analysis/replay.json` records civ colours, frame counts, turn ranges and the commands used.

## Findings

| Game | Turns drawn | Frames | Highlight | Outcome |
|---|---|---|---|---|
| g44 Brazil | 2–124 | 665 | India | India Culture victory T124 |
| g41 England | 2–234 | 756 | Sumeria | Sumeria Science victory T234 |
| g37 Rome | 2–176 | 582 | Rome | Rome Domination victory T176 |

Three stills per game were saved beside the MP4s and checked by eye: territory fills track conquest and expansion, the highlighted civ's outline is visible, and the agent colour reads stronger than the AI palette.

## Caveats

Terrain uses only the first of the six mapstatic ints (Civ 6 base-game terrain index); features and rivers are omitted for a flat look. City-state territory is coloured by type but left out of the legend. Ownership deltas only list plots that changed that turn, so a missing archive row would freeze territory until the next delta.
