# Territory replays

## Question

Can civ6-mcp's mapstatic and mapturns data drive a clean territory timelapse for the video cut?

## Method

`tools/analysis/replay.py` loads `mapstatic_*.json` (grid, terrain as 6 ints per plot, initial owners and cities, players) and applies each `mapturns_*.jsonl` delta (flat `[plot, pid]` owner pairs and the full city list). It crops to the land bounding box plus a 2-hex water margin, scales the map to fill the 1080 px frame width, and spends the leftover height on a large turn counter (optional `--caption` under it) and legend. Owned tiles are solid civ colours (light terrain tint at most): agent warm accent, `--highlight` civ a strong cool contrast with a thick outline, other AI muted but distinct; unowned land and water are each one flat colour. City dots scale by population, capitals are ringed. Highlight markers in the legend are drawn polygons (Arial has no star glyph). Frames are 1080×1350 RGB, 30 fps, each turn held so a 200-turn game is about 20 s, last frame held 2 s, encoded with ffmpeg to H.264. Pillow is required (`uv run --with pillow …`).

Rendered for the cut: g44 (highlight India), g41 (highlight Sumeria), g37 (highlight Rome). MP4s stay under `tmp/replay/` (gitignored). `results/analysis/replay.json` records civ colours, frame counts, turn ranges and the commands used.

## Findings

| Game | Turns drawn | Frames | Highlight | Outcome |
|---|---|---|---|---|
| g44 Brazil | 2–124 | 665 | India | India Culture victory T124 |
| g41 England | 2–234 | 756 | Sumeria | Sumeria Science victory T234 |
| g37 Rome | 2–176 | 582 | Rome | Rome Domination victory T176 |

Three stills per game were saved beside the MP4s and checked by eye: the cropped map fills the frame width, owned land reads as solid civ colour over flat unowned/water, the highlight civ's thick outline and drawn legend star are clear, and the agent warm accent stays stronger than the muted AI palette.

## Caveats

Terrain uses only the first of the six mapstatic ints (Civ 6 base-game terrain index); features and rivers are omitted for a flat look. City-state territory is coloured by type but left out of the legend. Ownership deltas only list plots that changed that turn, so a missing archive row would freeze territory until the next delta.
