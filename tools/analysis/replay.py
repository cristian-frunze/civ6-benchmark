"""Render a territory replay of one Civ VI game from civ6-mcp mapstatic/mapturns data.

Draws pointy-top hexes (odd rows shifted east), water/land from terrain, each civ's territory
in a distinct colour (agent strong, AI muted), city dots sized by population, capitals marked,
a turn counter, optional caption, and a small legend. Assembles frames with ffmpeg into H.264
MP4 at 1080x1350.

Requires Pillow. Run with:

    uv run --with pillow python3 tools/analysis/replay.py --game g44-opus-brazil-religious-king \\
        --runs-dir /path/to/runs --highlight India --caption "India closes the culture gap"

    # three video games for the CTO cut, plus results/analysis/replay.json:
    uv run --with pillow python3 tools/analysis/replay.py --batch \\
        --runs-dir /path/to/runs --write-meta
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analysis import common  # noqa: E402

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError as e:  # pragma: no cover
    raise SystemExit(
        "Pillow is required. Run with: uv run --with pillow python3 tools/analysis/replay.py ..."
    ) from e

# Flat base colours: owned land uses civ fills; terrain is only a light tint on top.
UNOWNED_LAND = (214, 208, 196)
WATER = (78, 118, 148)
# Agent = strong warm accent; highlight = strong cool contrast (set in player_meta).
AGENT_RGB = (255, 84, 48)
HIGHLIGHT_RGB = (40, 110, 255)

# Major civ palette (warroom MAJOR_COLORS), then city-state type colours.
MAJOR_COLORS = [
    "#ff5d47", "#3db8ff", "#ffc53d", "#a77bff", "#31d8a5", "#ff7eb6",
    "#ff9b3d", "#e9e4d8", "#8fd14f", "#4f7bff", "#c9a77c", "#e05cff",
]
CS_COLORS = {
    "Scientific": "#5f86b8", "Cultural": "#8e6aa3", "Militaristic": "#a65050",
    "Religious": "#b9b4a8", "Trade": "#b3a24a", "Industrial": "#b07a45",
}

# Civ 6 base-game terrain indexes (MapEnums): used only as a light tint on owned land.
TERRAIN_RGB = [
    (90, 130, 80), (100, 140, 90), (140, 145, 138),       # grassland
    (130, 125, 80), (140, 135, 90), (140, 145, 138),       # plains
    (170, 150, 100), (180, 160, 110), (140, 145, 138),     # desert
    (110, 125, 118), (120, 135, 128), (140, 145, 138),     # tundra
    (200, 208, 214), (210, 216, 220), (220, 226, 230),     # snow
    (70, 110, 140), (40, 70, 100),                         # coast, ocean
]
WATER_IDX = {15, 16}

W_OUT, H_OUT = 1080, 1350
SQ3 = 3 ** 0.5
LAND_MARGIN = 2  # hexes of water kept around the land bbox
TERRAIN_TINT = 0.12  # owned land: solid civ colour with at most this much terrain

# Games rendered for the video cut: (game id substring or full id, highlight civ name).
BATCH = [
    ("g44-opus-brazil-religious-king", "India"),
    ("g41-opus-england-domination-king", "Sumeria"),
    ("g37-opus-rome-domination", "Rome"),
]


def nice_civ(raw: str | None) -> str:
    s = (raw or "").strip()
    for p in ("CIVILIZATION_", "LEADER_"):
        if s.upper().startswith(p):
            s = s[len(p):]
    if s.isupper() or "_" in s:
        s = " ".join(w.capitalize() for w in s.replace("_", " ").split())
    return s or "Unknown"


def nice_city(raw: str | None) -> str:
    s = (raw or "").strip()
    if s.upper().startswith("LOC_CITY_NAME_"):
        s = " ".join(w.capitalize() for w in s[len("LOC_CITY_NAME_"):].split("_"))
    return s


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mute(rgb: tuple[int, int, int], factor: float = 0.62) -> tuple[int, int, int]:
    """Pull a colour toward mid-grey for non-highlight AI civs; keep them distinguishable."""
    return tuple(int(c * factor + 150 * (1 - factor)) for c in rgb)  # type: ignore[return-value]


def find_map_files(game: str, runs: Path) -> tuple[Path, Path]:
    civ = runs / game / "archive" / "civ6mcp"
    if not civ.is_dir():
        raise FileNotFoundError(f"no civ6mcp archive for {game} under {runs}")
    statics = sorted(civ.glob("mapstatic_*.json"))
    turns = sorted(civ.glob("mapturns_*.jsonl"))
    if not statics or not turns:
        raise FileNotFoundError(f"missing mapstatic/mapturns in {civ}")
    return statics[-1], turns[-1]


def load_static(path: Path) -> dict:
    return json.loads(path.read_text())


def load_turn_deltas(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def terrain_bytes(flat: list[int], n: int) -> list[int]:
    """First of each 6-int plot tuple is the Civ 6 terrain index."""
    out = []
    for i in range(n):
        v = flat[i * 6] if i * 6 < len(flat) else 255
        out.append(v if isinstance(v, int) and 0 <= v < 255 else 255)
    return out


def apply_owners(owners: list[int], delta: list[int]) -> None:
    """mapturns owners is a flat [plot_index, pid, ...] of plots that changed."""
    n = len(owners)
    for i in range(0, len(delta) - 1, 2):
        idx, pid = delta[i], delta[i + 1]
        if isinstance(idx, int) and 0 <= idx < n:
            owners[idx] = pid


def best_seam(owners: list[int], terrain: list[int], w: int, h: int) -> int:
    """East-west wrap cut that crosses the least territory and land (warroom logic)."""
    best, seam = math.inf, 0
    for x in range(w):
        cost = 0
        for y in range(h):
            i = y * w + x
            cost += (3 if owners[i] >= 0 else 0) + (1 if terrain[i] < 15 else 0)
        if cost < best:
            best, seam = cost, x
    return seam


def land_crop(terrain: list[int], w: int, h: int, seam: int, margin: int = LAND_MARGIN) -> tuple[int, int, int, int]:
    """Inclusive (c0, y0, c1, y1) in seam-shifted column space and data y, land + water margin."""
    cols: list[int] = []
    rows: list[int] = []
    for y in range(h):
        for x in range(w):
            if terrain[y * w + x] >= 15:
                continue
            cols.append((x - seam + w) % w)
            rows.append(y)
    if not cols:
        return 0, 0, w - 1, h - 1
    c0 = max(0, min(cols) - margin)
    c1 = min(w - 1, max(cols) + margin)
    y0 = max(0, min(rows) - margin)
    y1 = min(h - 1, max(rows) + margin)
    return c0, y0, c1, y1


def map_pixel_size(ncols: int, nrows: int, frame_w: int, side_pad: int = 10) -> tuple[float, float, float]:
    """Hex size s and map pixel (width, height) when the map fills frame_w."""
    usable = frame_w - side_pad * 2
    s = usable / (SQ3 * (ncols + 0.5))
    mw = usable
    mh = (1.5 * (nrows - 1) + 2) * s
    return s, mw, mh


def player_meta(static: dict, agent_civ: str, highlight: str | None) -> dict[int, dict]:
    """pid -> {name, color_rgb, is_agent, is_cs, is_highlight, capital_xy}."""
    players = static.get("players") or []
    majors = [p for p in players if not p.get("csType")]
    hl = (highlight or "").lower()
    meta: dict[int, dict] = {}
    for i, p in enumerate(majors):
        pid = p["pid"]
        name = nice_civ(p.get("civ"))
        is_agent = name.lower() == agent_civ.lower()
        is_hl = bool(hl) and name.lower() == hl
        base = hex_to_rgb(MAJOR_COLORS[i % len(MAJOR_COLORS)])
        if is_agent:
            color = AGENT_RGB
        elif is_hl:
            color = HIGHLIGHT_RGB
        else:
            color = mute(base)
        meta[pid] = {
            "name": name,
            "color": color,
            "is_agent": is_agent,
            "is_highlight": is_hl,
            "is_cs": False,
        }
    for p in players:
        if not p.get("csType"):
            continue
        pid = p["pid"]
        meta[pid] = {
            "name": nice_civ(p.get("civ")),
            "color": hex_to_rgb(CS_COLORS.get(p["csType"], "#8a8f96")),
            "is_agent": False,
            "is_highlight": False,
            "is_cs": True,
        }
    for c in static.get("initialCities") or []:
        pid = c.get("pid")
        if pid in meta and "capital_xy" not in meta[pid]:
            meta[pid]["capital_xy"] = (c["x"], c["y"])
    return meta


def resolve_game(arg: str) -> dict:
    """Accept g44, g44-..., or a full results folder name."""
    games = {g["id"]: g for g in common.games(include_stopped=True)}
    if arg in games:
        return games[arg]
    if arg.startswith("g") and arg[1:].isdigit():
        n = int(arg[1:])
        for g in games.values():
            if g["n"] == n:
                return g
    matches = [g for gid, g in games.items() if gid.startswith(arg) or arg in gid]
    if len(matches) == 1:
        return matches[0]
    raise SystemExit(f"unknown game {arg!r}")


def build_states(static: dict, deltas: list[dict]) -> list[tuple[int, list[int], list[dict]]]:
    """Return [(turn, owners, cities), ...] for every turn that has a map snapshot."""
    w, h = static["gridW"], static["gridH"]
    n = w * h
    owners = list(static.get("initialOwners") or [-1] * n)[:n]
    owners += [-1] * (n - len(owners))
    cities = list(static.get("initialCities") or [])
    base = static.get("initialTurn") or 0
    out: list[tuple[int, list[int], list[dict]]] = []
    by_turn = {r["turn"]: r for r in deltas if isinstance(r.get("turn"), int)}
    turns = sorted(t for t in by_turn if t >= base)
    if base not in by_turn:
        out.append((base, list(owners), list(cities)))
    for t in turns:
        r = by_turn[t]
        if r.get("owners"):
            apply_owners(owners, r["owners"])
        if r.get("cities"):
            cities = list(r["cities"])
        out.append((t, list(owners), list(cities)))
    return out


def hex_points(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
    hw = (SQ3 / 2) * r
    return [
        (cx, cy - r), (cx + hw, cy - r / 2), (cx + hw, cy + r / 2),
        (cx, cy + r), (cx - hw, cy + r / 2), (cx - hw, cy - r / 2),
    ]


def star_points(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
    """Five-point star polygon (drawn ourselves; Arial has no ★ glyph)."""
    pts: list[tuple[float, float]] = []
    for k in range(5):
        a_out = math.radians(-90 + k * 72)
        a_in = math.radians(-90 + k * 72 + 36)
        pts.append((cx + r * math.cos(a_out), cy + r * math.sin(a_out)))
        pts.append((cx + r * 0.45 * math.cos(a_in), cy + r * 0.45 * math.sin(a_in)))
    return pts


def layout(
    w: int,
    h: int,
    seam: int,
    map_box: tuple[int, int, int, int],
    crop: tuple[int, int, int, int],
) -> tuple[list[tuple[float, float] | None], float]:
    """Pixel centers for plots inside the land crop; prefer filling map_box width."""
    left, top, right, bottom = map_box
    bw, bh = right - left, bottom - top
    c0, y0, c1, y1 = crop
    ncols = c1 - c0 + 1
    nrows = y1 - y0 + 1
    pad = 6
    s_w = (bw - pad * 2) / (SQ3 * (ncols + 0.5))
    s_h = (bh - pad * 2) / (1.5 * (nrows - 1) + 2)
    # Prefer width fill; only shrink if the box is shorter than the natural height.
    s = s_w if s_w * (1.5 * (nrows - 1) + 2) <= bh - pad * 2 + 0.5 else min(s_w, s_h)
    map_w = SQ3 * s * (ncols + 0.5)
    map_h = (1.5 * (nrows - 1) + 2) * s
    ox = left + (bw - map_w) / 2
    oy = top + max(0.0, (bh - map_h) / 2)
    centers: list[tuple[float, float] | None] = [None] * (w * h)
    for y in range(h):
        for x in range(w):
            i = y * w + x
            col = (x - seam + w) % w
            if col < c0 or col > c1 or y < y0 or y > y1:
                continue
            lc = col - c0
            row = y1 - y  # y1 (north of crop) at top
            cx = ox + SQ3 * s * (lc + 0.5 * (y & 1)) + (SQ3 * s) / 2
            cy = oy + 1.5 * s * row + s
            centers[i] = (cx, cy)
    return centers, s


def owned_fill(civ_rgb: tuple[int, int, int], tidx: int) -> tuple[int, int, int]:
    """Solid civ colour with a light terrain tint at most."""
    if 0 <= tidx < len(TERRAIN_RGB) and tidx not in WATER_IDX:
        terr = TERRAIN_RGB[tidx]
        a = TERRAIN_TINT
        return tuple(int(civ_rgb[c] * (1 - a) + terr[c] * a) for c in range(3))  # type: ignore[return-value]
    return civ_rgb


def chrome_heights(map_h: float, caption: str | None) -> tuple[int, int, float]:
    """(header_h, legend_h, map_h) — map fills frame width; chrome is content-sized and large."""
    gap = 10
    header_h = 120 if caption else 82
    # Two rows of large swatches + title + source line.
    legend_h = 200
    budget = H_OUT - header_h - legend_h - gap
    if map_h > budget:
        map_h = float(budget)
    else:
        # Leftover after width-fill: grow the legend a little, keep a small gap under the map.
        spare = budget - map_h
        legend_h = int(legend_h + min(80, spare * 0.55))
    return header_h, legend_h, map_h


def draw_frame(
    terrain: list[int],
    owners: list[int],
    cities: list[dict],
    meta: dict[int, dict],
    w: int,
    h: int,
    seam: int,
    crop: tuple[int, int, int, int],
    turn: int,
    end_turn: int,
    agent_name: str,
    highlight: str | None,
    caption: str | None,
    font_xl,
    font_lg,
    font_sm,
    font_xs,
) -> Image.Image:
    img = Image.new("RGB", (W_OUT, H_OUT), (248, 246, 240))
    draw = ImageDraw.Draw(img)

    c0, y0, c1, y1 = crop
    ncols, nrows = c1 - c0 + 1, y1 - y0 + 1
    _, _, ideal_map_h = map_pixel_size(ncols, nrows, W_OUT, side_pad=10)
    header_h, legend_h, map_h = chrome_heights(ideal_map_h, caption)
    map_top = header_h
    legend_top = int(map_top + map_h + 10)
    if legend_top + legend_h > H_OUT:
        legend_top = H_OUT - legend_h
        map_h = max(200.0, legend_top - map_top - 10)
    map_box = (10, map_top, W_OUT - 10, int(map_top + map_h))
    centers, s = layout(w, h, seam, map_box, crop)
    r = s + 0.45

    # Base: flat water / flat unowned land (no terrain mosaic).
    for i, tidx in enumerate(terrain):
        pt = centers[i]
        if pt is None:
            continue
        cx, cy = pt
        pts = hex_points(cx, cy, r)
        if tidx in WATER_IDX or tidx >= len(TERRAIN_RGB):
            fill = WATER
        else:
            fill = UNOWNED_LAND
        draw.polygon(pts, fill=fill)

    # Owned land: solid civ colours with a light terrain tint.
    for i, pid in enumerate(owners):
        if not isinstance(pid, int) or pid < 0 or pid not in meta:
            continue
        pt = centers[i]
        if pt is None:
            continue
        cx, cy = pt
        col = owned_fill(meta[pid]["color"], terrain[i])
        draw.polygon(hex_points(cx, cy, r), fill=col)

    # Thick outline for the highlighted civ.
    if highlight:
        hl_pids = [pid for pid, m in meta.items() if m["name"].lower() == highlight.lower()]
        if hl_pids:
            hl = hl_pids[0]
            for i, pid in enumerate(owners):
                if pid != hl:
                    continue
                pt = centers[i]
                if pt is None:
                    continue
                cx, cy = pt
                draw.polygon(hex_points(cx, cy, r * 0.94), outline=(18, 18, 18), width=3)

    # Cities.
    for c in cities:
        x, y, pid = c.get("x"), c.get("y"), c.get("pid")
        if not isinstance(x, int) or not isinstance(y, int) or not (0 <= x < w and 0 <= y < h):
            continue
        i = y * w + x
        pt = centers[i]
        if pt is None:
            continue
        cx, cy = pt
        pop = c.get("pop") or 1
        rad = max(3.5, min(12.0, 2.4 + math.sqrt(max(pop, 1)) * 1.7))
        col = meta.get(pid, {}).get("color", (90, 90, 90))
        is_cap = meta.get(pid, {}).get("capital_xy") == (x, y)
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=col, outline=(20, 20, 20), width=1)
        if is_cap:
            draw.ellipse(
                [cx - rad - 3, cy - rad - 3, cx + rad + 3, cy + rad + 3],
                outline=(20, 20, 20), width=2,
            )

    # Header: large turn counter, optional caption under it.
    title = f"{agent_name}  ·  turn {turn} / {end_turn}"
    draw.text((24, 14), title, fill=(30, 28, 24), font=font_xl)
    y_cursor = 14 + 46
    if caption:
        draw.text((24, y_cursor), caption, fill=(40, 38, 34), font=font_lg)
        y_cursor += 32
    draw.text((24, min(y_cursor, header_h - 22)), "Territory replay from civ6-mcp map data",
              fill=(110, 105, 95), font=font_xs)

    # Legend: major civs only, agent first. Highlight gets a drawn star (no ★ glyph).
    majors = sorted(
        ((pid, m) for pid, m in meta.items() if not m["is_cs"]),
        key=lambda kv: (not kv[1]["is_agent"], kv[1]["name"]),
    )
    lx = 24
    ly = legend_top + 8
    draw.text((lx, ly), "Civs", fill=(80, 75, 65), font=font_sm)
    ly += 30
    row_h = 38
    sw = 20
    col_w = (W_OUT - 48) // 4
    for i, (pid, m) in enumerate(majors):
        row, col = divmod(i, 4)
        x = lx + col * col_w
        y = ly + row * row_h
        draw.rectangle([x, y, x + sw, y + sw], fill=m["color"], outline=(40, 40, 40))
        label = m["name"] + (" (agent)" if m["is_agent"] else "")
        draw.text((x + sw + 8, y + 1), label, fill=(30, 28, 24), font=font_sm)
        if highlight and m["name"].lower() == highlight.lower():
            bbox = draw.textbbox((x + sw + 8, y + 1), label, font=font_sm)
            sx = bbox[2] + 14
            sy = y + sw / 2
            draw.polygon(star_points(sx, sy, 8), fill=m["color"], outline=(30, 28, 24))

    draw.text(
        (24, H_OUT - 24),
        "Source: civ6-mcp mapstatic + mapturns · odd-r pointy hexes · y=0 south · land crop +2",
        fill=(130, 125, 115),
        font=font_xs,
    )
    return img


def fonts():
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial.ttf",
    ]
    path = next((p for p in candidates if Path(p).exists()), None)
    if path:
        return (
            ImageFont.truetype(path, 44),
            ImageFont.truetype(path, 28),
            ImageFont.truetype(path, 20),
            ImageFont.truetype(path, 13),
        )
    d = ImageFont.load_default()
    return d, d, d, d


def frames_per_turn_default(n_turns: int) -> int:
    """Hold each turn so a 200-turn game is about 20 s at 30 fps."""
    if n_turns <= 0:
        return 3
    return max(1, round(20 * 30 / n_turns))


def render_game(
    game: dict,
    runs: Path,
    out: Path,
    frames_per_turn: int | None,
    from_turn: int | None,
    to_turn: int | None,
    highlight: str | None,
    caption: str | None = None,
    stills_dir: Path | None = None,
    stills_count: int = 3,
) -> dict:
    static_path, turns_path = find_map_files(game["id"], runs)
    static = load_static(static_path)
    deltas = load_turn_deltas(turns_path)
    w, h = static["gridW"], static["gridH"]
    n = w * h
    terrain = terrain_bytes(static.get("terrain") or [], n)
    meta = player_meta(static, game["civ"], highlight)
    states = build_states(static, deltas)
    if from_turn is not None:
        states = [s for s in states if s[0] >= from_turn]
    if to_turn is not None:
        states = [s for s in states if s[0] <= to_turn]
    if not states:
        raise SystemExit(f"no map turns in range for {game['id']}")

    fpt = frames_per_turn if frames_per_turn is not None else frames_per_turn_default(len(states))
    # Seam from the last ownership state so the cut stays stable; crop to land + margin.
    seam = best_seam(states[-1][1], terrain, w, h)
    crop = land_crop(terrain, w, h, seam)
    font_xl, font_lg, font_sm, font_xs = fonts()

    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W_OUT}x{H_OUT}", "-r", "30",
        "-i", "-",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
        "-movflags", "+faststart",
        str(out),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    still_idxs = []
    if stills_dir is not None and stills_count > 0:
        stills_dir.mkdir(parents=True, exist_ok=True)
        if len(states) == 1:
            still_idxs = [0]
        else:
            still_idxs = sorted({0, len(states) // 2, len(states) - 1})[:stills_count]

    frame_count = 0
    try:
        for si, (turn, owners, cities) in enumerate(states):
            frame = draw_frame(
                terrain, owners, cities, meta, w, h, seam, crop, turn, game["end_turn"],
                f"g{game['n']} {game['civ']}", highlight, caption,
                font_xl, font_lg, font_sm, font_xs,
            )
            if si in still_idxs and stills_dir is not None:
                frame.save(stills_dir / f"{game['id']}_t{turn:04d}.png")
            raw = frame.tobytes()
            hold = fpt
            if si == len(states) - 1:
                hold = max(hold, 60)  # last frame 2 s at 30 fps
            for _ in range(hold):
                proc.stdin.write(raw)
                frame_count += 1
        proc.stdin.close()
        err = proc.stderr.read() if proc.stderr else b""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg failed ({rc}): {err[-800:].decode(errors='replace')}")
    except BrokenPipeError as e:
        err = proc.stderr.read() if proc.stderr else b""
        raise RuntimeError(f"ffmpeg pipe broke: {err[-800:].decode(errors='replace')}") from e

    colors = {
        m["name"]: {
            "rgb": list(m["color"]),
            "agent": m["is_agent"],
            "highlight": m.get("is_highlight", False),
            "pid": pid,
        }
        for pid, m in meta.items() if not m["is_cs"]
    }
    cmd_str = (
        f"uv run --with pillow python3 tools/analysis/replay.py --game {game['id']} "
        f"--runs-dir {runs} --out {out}"
        + (f" --highlight {highlight}" if highlight else "")
        + (f" --caption {caption!r}" if caption else "")
        + (f" --frames-per-turn {fpt}" if frames_per_turn is not None else "")
    )
    return {
        "game": game["id"],
        "n": game["n"],
        "civ": game["civ"],
        "winner": game.get("winner"),
        "victory": game.get("victory"),
        "outcome": game.get("outcome"),
        "end_turn": game["end_turn"],
        "turn_range": [states[0][0], states[-1][0]],
        "n_turn_states": len(states),
        "frames_per_turn": fpt,
        "frame_count": frame_count,
        "resolution": [W_OUT, H_OUT],
        "fps": 30,
        "highlight": highlight,
        "caption": caption,
        "civ_colors": colors,
        "out": str(out),
        "command": cmd_str,
        "map_grid": [w, h],
        "seam_x": seam,
        "land_crop": list(crop),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--game", help="game id or gN")
    ap.add_argument("--runs-dir", type=Path, default=common.RUNS)
    ap.add_argument("--out", type=Path, default=None, help="default tmp/replay/<game>.mp4")
    ap.add_argument("--frames-per-turn", type=int, default=None)
    ap.add_argument("--from-turn", type=int, default=None)
    ap.add_argument("--to-turn", type=int, default=None)
    ap.add_argument("--highlight", default=None, help="strong colour + thick outline for this civ")
    ap.add_argument("--caption", default=None, help="large line drawn under the turn counter")
    ap.add_argument("--batch", action="store_true", help="render g44, g41, g37 with their highlights")
    ap.add_argument("--write-meta", action="store_true", help="write results/analysis/replay.json")
    ap.add_argument("--stills", type=Path, default=Path("tmp/replay"), help="directory for PNG stills")
    args = ap.parse_args()

    runs = args.runs_dir

    metas = []
    if args.batch:
        jobs = [(g, h, args.caption) for g, h in BATCH]
    else:
        if not args.game:
            ap.error("pass --game or --batch")
        jobs = [(args.game, args.highlight, args.caption)]

    for game_arg, highlight, caption in jobs:
        g = resolve_game(game_arg)
        out = args.out
        if out is None or args.batch:
            out = Path("tmp/replay") / f"{g['id']}.mp4"
        print(f"rendering {g['id']} highlight={highlight} -> {out}", flush=True)
        meta = render_game(
            g, runs, out, args.frames_per_turn, args.from_turn, args.to_turn,
            highlight, caption=caption, stills_dir=args.stills, stills_count=3,
        )
        print(
            f"  turns {meta['turn_range'][0]}-{meta['turn_range'][1]}  "
            f"frames={meta['frame_count']}  fpt={meta['frames_per_turn']}  "
            f"crop={meta['land_crop']}",
            flush=True,
        )
        metas.append(meta)

    if args.write_meta or args.batch:
        payload = {"games": metas, "notes": "MP4s live under tmp/replay/ (gitignored); only this JSON is committed."}
        path = common.write_out("replay", payload)
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
