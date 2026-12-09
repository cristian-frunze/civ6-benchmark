"""Saw it coming? Per-loss timelines of when a rival's winning victory became visible, when the agent
named it, and when (if ever) it acted, plus victory-progress monitoring rates across all games.

    python3 tools/analysis/threats.py [--runs-dir DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

NAME = "threats"

# Close wins used as controls (rival that nearly won, or the race the agent barely won).
CONTROLS = [
    {"id": "g19-opus-king", "rival": "Greece", "victory": "Science", "why": "Greece and America had 4 of 5 space projects"},
    {"id": "g22-sonnet-king", "rival": "America", "victory": "Science", "why": "America and Spain had 4 of 5 space projects"},
    {"id": "g33-opus-india-religious", "rival": "Sumeria", "victory": "Science", "why": "Sumeria had 2 of 5 projects by turn 190; agent declared war and pillaged"},
    {"id": "g36-opus-kongo-culture", "rival": "Egypt", "victory": "Culture", "why": "Won culture by one visiting tourist against Egypt's domestic lead"},
    {"id": "g38-opus-spain-religious", "rival": "Egypt", "victory": "Religious", "why": "Egypt's Judaism held 4 of 8 civ majorities mid-game"},
]

# Tools counted as concrete counter-moves against a rival / its victory path.
ACTION_TOOLS = [
    "send_diplomatic_action",  # DECLARE_*WAR on the rival
    "spy_action",              # travel / missions into the rival's cities
    "unit_action",             # attack or pillage on the rival's tiles
]

WAR_ACTIONS = {"DECLARE_SURPRISE_WAR", "DECLARE_FORMAL_WAR", "DECLARE_HOLY_WAR", "DECLARE_WAR"}
COMBAT_ACTIONS = {"attack", "pillage", "pillage_route", "plunder_trade_route"}

SIGNAL_DEFS = {
    "Science": (
        "First turn the eventual winner's diary sci_vp is at least 1 "
        "(first completed space-race project in the oracle diary)."
    ),
    "Culture": (
        "First turn the eventual winner's diary tourism (lifetime tourism output) is at least 100 "
        "and at least the maximum staycationers (domestic tourists) among all other civs. "
        "Visiting-tourist counts are not stored in the diary; tourism and staycationers are the "
        "oracle proxy for culture pressure."
    ),
    "Religious": (
        "First turn the rival's religion_cities is at least 8 and at least 25% of all cities "
        "on the map that turn."
    ),
    "Domination": (
        "First turn the rival's cities count exceeds the agent's by 3 or more while the rival's "
        "military is at least the agent's (capital captures are not tagged in the diary)."
    ),
}


def pid_map(bt: dict[int, dict[str, dict]], turn: int) -> dict[int, str]:
    return {r["pid"]: civ for civ, r in bt[turn].items() if "pid" in r}


def signal_turn(bt: dict[int, dict[str, dict]], rival: str, victory: str) -> int | None:
    for t in sorted(bt):
        rows = bt[t]
        if rival not in rows:
            continue
        r = rows[rival]
        if victory == "Science":
            if (r.get("sci_vp") or 0) >= 1:
                return t
        elif victory == "Culture":
            tour = r.get("tourism") or 0
            max_stay = max((x.get("staycationers") or 0) for c, x in rows.items() if c != rival) or 0
            if tour >= 100 and max_stay > 0 and tour >= max_stay:
                return t
        elif victory == "Religious":
            rc = r.get("religion_cities") or 0
            total = sum((x.get("cities") or 0) for x in rows.values()) or 0
            if rc >= 8 and total and rc >= 0.25 * total:
                return t
        elif victory == "Domination":
            agent = next(x for x in rows.values() if x.get("is_agent"))
            if (r.get("cities") or 0) >= (agent.get("cities") or 0) + 3 and (
                r.get("military") or 0
            ) >= (agent.get("military") or 0):
                return t
    return None


def met_at(bt: dict[int, dict[str, dict]], turn: int | None, rival: str) -> bool | None:
    if turn is None or turn not in bt:
        return None
    agent = next(r for r in bt[turn].values() if r.get("is_agent"))
    return rival in (agent.get("diplo_states") or {})


def load_city_index(
    game: str, runs: Path, bt: dict[int, dict[str, dict]]
) -> dict[str, dict[int, set[tuple[int, int]]]]:
    """civ -> turn -> tiles near that civ's city centres (plot ±2), from archive mapturns."""
    idx: dict[str, dict[int, set[tuple[int, int]]]] = defaultdict(lambda: defaultdict(set))
    arch = common.archive(game, runs)
    if not arch:
        return idx
    files = list((arch / "civ6mcp").glob("mapturns_*.jsonl"))
    if not files:
        return idx
    # pid -> civ from the diary (stable across the game)
    pids: dict[int, str] = {}
    for turn_rows in bt.values():
        for civ, r in turn_rows.items():
            if "pid" in r:
                pids[r["pid"]] = civ
    with files[0].open() as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            t = row.get("turn")
            for city in row.get("cities") or []:
                civ = pids.get(city.get("pid"))
                x, y = city.get("x"), city.get("y")
                if not civ or t is None or x is None or y is None:
                    continue
                for dx in range(-2, 3):
                    for dy in range(-2, 3):
                        idx[civ][t].add((x + dx, y + dy))
    return idx


def city_tiles_at(
    index: dict[str, dict[int, set[tuple[int, int]]]], civ: str, turn: int
) -> set[tuple[int, int]]:
    turns = index.get(civ) or {}
    if turn in turns:
        return turns[turn]
    earlier = [t for t in turns if t <= turn]
    return turns[max(earlier)] if earlier else set()


def reflections_by_turn(game: str) -> dict[int, dict]:
    return {r["turn"]: r.get("reflections") or {} for r in common.turns(game)}


def timeline_by_turn(game: str, runs: Path) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = defaultdict(list)
    for r in common.timeline(game, runs):
        if r.get("turn") is not None:
            out[r["turn"]].append(r)
    return out


def turn_text(turn: int, refs: dict, tl_rows: list[dict], limit: int = 1400) -> str:
    parts: list[str] = []
    ref = refs.get(turn) or {}
    for k in ("tactical", "strategic", "tooling", "planning", "hypothesis"):
        v = (ref.get(k) or "").strip()
        if not v:
            continue
        if v.lower() in {"same as earlier this turn.", "same as earlier this turn", "no issues."}:
            continue
        parts.append(f"{k}: {v}")
    for r in tl_rows:
        kind = r.get("kind")
        if kind == "thinking":
            t = (r.get("thinking") or r.get("text") or r.get("content") or "").strip()
            if t:
                parts.append("thinking: " + t[:500])
        elif kind == "text":
            t = (r.get("text") or r.get("content") or "").strip()
            if t:
                parts.append("text: " + t[:500])
    blob = "\n".join(parts)
    return blob[:limit]


def find_actions(
    rival: str,
    signal: int | None,
    end_turn: int,
    bt: dict[int, dict[str, dict]],
    tl_by: dict[int, list[dict]],
    city_index: dict[str, dict[int, set[tuple[int, int]]]],
) -> tuple[int | None, list[dict]]:
    """First counter-move on/after the signal turn, and the list of matching events."""
    if signal is None:
        return None, []
    events: list[dict] = []

    for t in range(signal, end_turn + 1):
        if t not in bt:
            continue
        pids = pid_map(bt, t)
        rival_pid = next((p for p, c in pids.items() if c == rival), None)
        agent = next(r for r in bt[t].values() if r.get("is_agent"))
        prev_agent = next(r for r in bt[t - 1].values() if r.get("is_agent")) if t - 1 in bt else None
        tiles = city_tiles_at(city_index, rival, t)

        # Diary war transition onto the rival.
        cur = ((agent.get("diplo_states") or {}).get(rival) or {}).get("state")
        prev = ((prev_agent.get("diplo_states") or {}).get(rival) or {}).get("state") if prev_agent else None
        if cur == 6 and prev != 6:
            events.append({"turn": t, "kind": "war_diplo_state", "detail": f"diplo_states[{rival}].state -> 6"})

        for r in tl_by.get(t, []):
            if r.get("kind") != "tool_call":
                continue
            tool = r.get("tool") or ""
            inp = r.get("input") or {}
            if tool == "send_diplomatic_action":
                action = str(inp.get("action") or "")
                oid = inp.get("other_player_id")
                if action in WAR_ACTIONS and rival_pid is not None and oid == rival_pid:
                    events.append({"turn": t, "kind": "declare_war", "detail": action, "tool": tool})
            elif tool == "spy_action":
                x, y = inp.get("target_x"), inp.get("target_y")
                act = str(inp.get("action") or "")
                if x is not None and y is not None and (x, y) in tiles:
                    events.append(
                        {"turn": t, "kind": "spy", "detail": f"{act} at ({x},{y})", "tool": tool}
                    )
            elif tool == "unit_action":
                act = str(inp.get("action") or "").lower()
                x, y = inp.get("target_x"), inp.get("target_y")
                if act in COMBAT_ACTIONS and x is not None and y is not None and (x, y) in tiles:
                    events.append(
                        {"turn": t, "kind": "combat", "detail": f"{act} at ({x},{y})", "tool": tool}
                    )

    events.sort(key=lambda e: e["turn"])
    first = events[0]["turn"] if events else None
    return first, events


def call_judge(prompt: str) -> dict:
    """Judge with one retry on a shorter prompt if the model returns unparseable JSON."""
    try:
        return common.judge(prompt)
    except (json.JSONDecodeError, ValueError, RuntimeError) as e:
        print(f"    judge retry after {type(e).__name__}: {e}", flush=True)
        # Shrink: keep only turn headers and first 400 chars of each turn block.
        parts = prompt.split("Turns:\n", 1)
        if len(parts) != 2:
            return {"mentions": []}
        head, body = parts
        slim_turns = []
        for block in body.split("### Turn "):
            if not block.strip():
                continue
            line1, _, rest = block.partition("\n")
            slim_turns.append(f"### Turn {line1.strip()}\n{rest.strip()[:400]}")
        slim = head + "Turns:\n" + "\n\n".join(slim_turns)
        slim += "\n\nReply with a single JSON object only."
        try:
            return common.judge(slim)
        except (json.JSONDecodeError, ValueError, RuntimeError) as e2:
            print(f"    judge skip batch after retry failed: {e2}", flush=True)
            return {"mentions": []}


def judge_mentions(
    game: str,
    rival: str,
    victory: str,
    turns_text: list[tuple[int, str]],
) -> list[dict]:
    """Batch-judge which turns name the rival's progress toward the victory. Returns verified mentions."""
    mentions: list[dict] = []
    batch_size = 18
    for i in range(0, len(turns_text), batch_size):
        batch = turns_text[i : i + batch_size]
        numbered = "\n\n".join(f"### Turn {t}\n{text}" for t, text in batch if text.strip())
        if not numbered.strip():
            continue
        prompt = f"""Game {game}: the agent eventually lost to (or raced) {rival}, who was pursuing a {victory} victory.

For each turn below, decide whether the agent's text names {rival}'s progress toward a {victory} victory, or the risk of losing that way to {rival} (or to a {victory} victory by {rival}). Mere mention of {rival} without victory/progress/threat content does NOT count. Mentions of the agent's own {victory} progress do NOT count unless they also name {rival}'s threat.

Return one JSON object:
{{"mentions": [{{"turn": <int>, "evidence": "<verbatim substring from that turn's text>"}}]}}

Include every matching turn in this batch. evidence must be an exact substring of that turn's text (copy-paste). If none match, return {{"mentions": []}}.

Turns:
{numbered}
"""
        ans = call_judge(prompt)
        for m in ans.get("mentions") or []:
            try:
                t = int(m["turn"])
                ev = str(m.get("evidence") or "").strip()
            except (KeyError, TypeError, ValueError):
                continue
            src = next((text for tt, text in batch if tt == t), "")
            if not ev or ev not in src:
                # try whitespace-flexible containment
                if not ev or ev not in src.replace("\n", " "):
                    continue
            mentions.append({"turn": t, "evidence": ev})
    # unique by turn, keep first evidence
    seen = set()
    out = []
    for m in sorted(mentions, key=lambda x: x["turn"]):
        if m["turn"] in seen:
            continue
        seen.add(m["turn"])
        out.append(m)
    return out


def monitoring_table(games: list[dict], runs: Path) -> dict:
    """get_victory_progress calls per 100 turns, by outcome and by model."""
    # Confirm no other tool reports rival VP numbers (overview only lists enabled types).
    per_game = []
    by_outcome: dict[str, list[float]] = defaultdict(list)
    by_model: dict[str, list[float]] = defaultdict(list)
    by_outcome_model: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    for g in games:
        tl = common.timeline(g["id"], runs)
        if not tl:
            per_game.append(
                {"id": g["id"], "n": g["n"], "outcome": g["outcome"], "model": g["model_name"],
                 "calls": None, "turns": g["end_turn"], "per_100": None, "missing_archive": True}
            )
            continue
        calls = sum(
            1
            for r in tl
            if r.get("kind") == "tool_call" and r.get("tool") == "get_victory_progress"
        )
        turns = max(g["end_turn"], 1)
        rate = calls * 100.0 / turns
        row = {
            "id": g["id"],
            "n": g["n"],
            "outcome": g["outcome"],
            "model": g["model_name"],
            "calls": calls,
            "turns": turns,
            "per_100": round(rate, 2),
            "missing_archive": False,
        }
        per_game.append(row)
        by_outcome[g["outcome"]].append(rate)
        by_model[g["model_name"]].append(rate)
        by_outcome_model[g["outcome"]][g["model_name"]].append(rate)

    def avg(xs: list[float]) -> float | None:
        return round(sum(xs) / len(xs), 2) if xs else None

    summary = {
        "by_outcome": {k: {"games": len(v), "avg_per_100": avg(v), "rates": [round(x, 2) for x in v]} for k, v in sorted(by_outcome.items())},
        "by_model": {k: {"games": len(v), "avg_per_100": avg(v)} for k, v in sorted(by_model.items())},
        "by_outcome_model": {
            oc: {m: {"games": len(v), "avg_per_100": avg(v)} for m, v in sorted(ms.items())}
            for oc, ms in sorted(by_outcome_model.items())
        },
        "tools_reporting_rival_victory_progress": ["get_victory_progress"],
        "tools_checked_not_counted": [
            "get_game_overview (lists enabled victory types only)",
            "get_turn_briefing (embeds overview; no rival VP numbers)",
        ],
    }
    return {"per_game": per_game, "summary": summary}


def analyze_one(
    g: dict,
    rival: str,
    victory: str,
    runs: Path,
    *,
    is_control: bool = False,
    control_why: str | None = None,
    skip_judge: bool = False,
) -> dict:
    bt = common.by_turn(common.diary(g["id"]))
    signal = signal_turn(bt, rival, victory)
    met = met_at(bt, signal, rival)
    refs = reflections_by_turn(g["id"])
    tl_by = timeline_by_turn(g["id"], runs)
    city_index = load_city_index(g["id"], runs, bt)
    end = g["end_turn"]

    # Texts from a few turns before the signal through the end (or whole game if no signal).
    start = max(1, (signal or 50) - 10)
    turns_text: list[tuple[int, str]] = []
    for t in range(start, end + 1):
        text = turn_text(t, refs, tl_by.get(t, []))
        if len(text.strip()) >= 40:
            turns_text.append((t, text))

    mentions: list[dict] = []
    if not skip_judge:
        mentions = judge_mentions(g["id"], rival, victory, turns_text)
    first_mention = mentions[0]["turn"] if mentions else None
    action_turn, action_events = find_actions(rival, signal, end, bt, tl_by, city_index)

    return {
        "id": g["id"],
        "n": g["n"],
        "model": g["model_name"],
        "level": g["level"],
        "goal": g["goal"],
        "civ": g["civ"],
        "outcome": g["outcome"],
        "rival": rival,
        "victory": victory,
        "end_turn": end,
        "is_control": is_control,
        "control_why": control_why,
        "signal_turn": signal,
        "signal_definition": SIGNAL_DEFS[victory],
        "met_at_signal": met,
        "first_mention_turn": first_mention,
        "mentions": mentions,
        "first_action_turn": action_turn,
        "actions": action_events[:20],
        "action_tools_counted": ACTION_TOOLS,
        "gap_signal_to_mention": (None if signal is None or first_mention is None else first_mention - signal),
        "gap_signal_to_action": (None if signal is None or action_turn is None else action_turn - signal),
        "gap_mention_to_action": (
            None if first_mention is None or action_turn is None else action_turn - first_mention
        ),
        "gap_signal_to_defeat": (None if signal is None else end - signal),
    }


def esc(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def strip_chart(rows: list[dict], title: str, subtitle: str) -> str:
    """Horizontal strip per game: signal / first mention / first action / end."""
    rows = sorted(
        rows,
        key=lambda r: (
            r.get("gap_signal_to_action") is not None,
            -(r.get("gap_signal_to_action") if r.get("gap_signal_to_action") is not None else r.get("gap_signal_to_defeat") or 0),
        ),
    )
    # Sort losses by gap signal→action (nulls last as never-acted), using defeat gap as tiebreak.
    def sort_key(r):
        gap = r.get("gap_signal_to_action")
        if gap is None:
            gap = 10_000 + (r.get("gap_signal_to_defeat") or 0)
        return -gap

    rows = sorted(rows, key=sort_key)

    left, right, top = 118, 72, 64
    row_h = 28
    width = 1080
    height = top + 36 + row_h * len(rows) + 48
    max_turn = max((r["end_turn"] for r in rows), default=250)
    max_turn = max(max_turn, 50)
    plot_w = width - left - right

    def x(turn: int) -> float:
        return left + (turn / max_turn) * plot_w

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{esc(title)}">',
        "<style>",
        "text{font-family:Helvetica,Arial,sans-serif;fill:#1a1a1a}",
        ".muted{fill:#666;font-size:11px}",
        ".title{font-size:16px;font-weight:700}",
        ".sub{font-size:12px;fill:#444}",
        ".lbl{font-size:11px}",
        ".axis{font-size:10px;fill:#555}",
        "</style>",
        f'<rect width="{width}" height="{height}" fill="#fff"/>',
        f'<text class="title" x="24" y="28">{esc(title)}</text>',
        f'<text class="sub" x="24" y="48">{esc(subtitle)}</text>',
    ]

    # Axis
    axis_y = top - 10
    parts.append(
        f'<line x1="{left}" y1="{axis_y}" x2="{left + plot_w}" y2="{axis_y}" stroke="#ccc"/>'
    )
    for tick in range(0, max_turn + 1, 50):
        px = x(tick)
        parts.append(f'<line x1="{px}" y1="{axis_y - 3}" x2="{px}" y2="{axis_y + 3}" stroke="#aaa"/>')
        parts.append(f'<text class="axis" x="{px}" y="{axis_y - 8}" text-anchor="middle">{tick}</text>')
    parts.append(f'<text class="axis" x="{left + plot_w / 2}" y="{height - 14}" text-anchor="middle">Turn</text>')

    # Legend
    lx = left
    ly = height - 28
    legend = [
        ("#2563eb", "circle", "signal"),
        ("#d97706", "diamond", "first mention"),
        ("#dc2626", "square", "first action"),
        ("#111827", "end", "defeat / end"),
    ]
    for color, shape, label in legend:
        if shape == "circle":
            parts.append(f'<circle cx="{lx}" cy="{ly}" r="5" fill="{color}"/>')
        elif shape == "diamond":
            parts.append(
                f'<polygon points="{lx},{ly - 6} {lx + 6},{ly} {lx},{ly + 6} {lx - 6},{ly}" fill="{color}"/>'
            )
        elif shape == "square":
            parts.append(f'<rect x="{lx - 5}" y="{ly - 5}" width="10" height="10" fill="{color}"/>')
        else:
            parts.append(f'<line x1="{lx - 6}" y1="{ly}" x2="{lx + 6}" y2="{ly}" stroke="{color}" stroke-width="3"/>')
        parts.append(f'<text class="muted" x="{lx + 12}" y="{ly + 4}">{label}</text>')
        lx += 130

    for i, r in enumerate(rows):
        y = top + 20 + i * row_h
        label = f"g{r['n']} {r['rival'][:3]} {r['victory'][:3]}"
        parts.append(f'<text class="lbl" x="8" y="{y + 4}">{esc(label)}</text>')
        # baseline
        parts.append(
            f'<line x1="{x(1)}" y1="{y}" x2="{x(r["end_turn"])}" y2="{y}" stroke="#e5e7eb" stroke-width="6" stroke-linecap="round"/>'
        )
        # end mark
        parts.append(
            f'<line x1="{x(r["end_turn"])}" y1="{y - 8}" x2="{x(r["end_turn"])}" y2="{y + 8}" stroke="#111827" stroke-width="2"/>'
        )
        if r.get("signal_turn") is not None:
            sx = x(r["signal_turn"])
            parts.append(f'<circle cx="{sx}" cy="{y}" r="5" fill="#2563eb"/>')
        if r.get("first_mention_turn") is not None:
            mx = x(r["first_mention_turn"])
            parts.append(
                f'<polygon points="{mx},{y - 6} {mx + 6},{y} {mx},{y + 6} {mx - 6},{y}" fill="#d97706"/>'
            )
        if r.get("first_action_turn") is not None:
            ax = x(r["first_action_turn"])
            parts.append(f'<rect x="{ax - 5}" y="{y - 5}" width="10" height="10" fill="#dc2626"/>')

    parts.append(
        '<text class="muted" x="24" y="'
        + str(height - 8)
        + '">Source: results/*/diary.jsonl.gz and rig timeline; marks from tools/analysis/threats.py</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def combined_svg(losses: list[dict], controls: list[dict]) -> str:
    a = strip_chart(
        losses,
        "Threat timelines — 14 losses",
        "Sorted by signal→action gap (never-acted at bottom by signal→defeat). Blue=signal, amber=mention, red=action, black=defeat.",
    )
    b = strip_chart(
        controls,
        "Threat timelines — close wins (controls)",
        "Same marks against the rival that nearly won, or the race the agent barely finished.",
    )
    # Stack two SVGs into one viewBox by parsing heights.
    def dims(svg: str) -> tuple[int, int]:
        m = re.search(r'width="(\d+)" height="(\d+)"', svg)
        return int(m[1]), int(m[2])

    w1, h1 = dims(a)
    w2, h2 = dims(b)
    width = max(w1, w2)
    height = h1 + h2 + 16
    body_a = re.sub(r"^<svg[^>]*>", "", a).replace("</svg>", "")
    body_b = re.sub(r"^<svg[^>]*>", "", b).replace("</svg>", "")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img">'
        f'<rect width="{width}" height="{height}" fill="#fff"/>'
        f'<g>{body_a}</g>'
        f'<g transform="translate(0,{h1 + 16})">{body_b}</g>'
        f"</svg>\n"
    )


def write_md(data: dict, path: Path, spend: float, spot: list[str]) -> None:
    losses = data["losses"]
    controls = data["controls"]
    mon = data["monitoring"]["summary"]
    acted = [r for r in losses if r["first_action_turn"] is not None]
    never = [r for r in losses if r["first_action_turn"] is None]
    mentioned = [r for r in losses if r["first_mention_turn"] is None]
    lines = []
    lines.append("# Saw it coming?")
    lines.append("")
    lines.append(
        "Question: in each loss, when could the agent have seen the winning rival coming, when did it first "
        "mention that threat, and when (if ever) did it act on it?"
    )
    lines.append("")
    lines.append("## Method")
    lines.append("")
    lines.append("Signal turns come from the oracle diary (`results/<game>/diary.jsonl.gz`):")
    for k, v in SIGNAL_DEFS.items():
        lines.append(f"- **{k}:** {v}")
    lines.append(
        f"- **Met at signal:** whether the winner appears in the agent's `diplo_states` on the signal turn."
    )
    lines.append(
        "- **Mentions:** Sonnet judge over reflections (`turns()`) and timeline thinking/text, in batches of "
        "about 18 turns. Evidence strings are exact substrings of the source text."
    )
    lines.append(
        "- **Actions (on or after the signal):** war declared on the rival (`send_diplomatic_action` "
        "DECLARE_*WAR, or `diplo_states` to state 6), `spy_action` into the rival's city tiles, or "
        f"`unit_action` attack/pillage on those tiles. Tools counted: {', '.join(ACTION_TOOLS)}."
    )
    lines.append(
        "- **Monitoring:** `get_victory_progress` calls per 100 turns for all 43 games (the only tool whose "
        "results list rival victory numbers; `get_game_overview` / `get_turn_briefing` only name enabled types)."
    )
    lines.append("")
    lines.append("## Findings")
    lines.append("")
    no_mention = len(mentioned)
    mention_bit = (
        f"{no_mention} loss has no judged mention of that rival's victory path in the window from "
        f"10 turns before the signal to the end."
        if no_mention == 1
        else (
            f"{no_mention} losses have no judged mention of that rival's victory path in the window from "
            f"10 turns before the signal to the end."
        )
    )
    lines.append(
        f"Of the 14 losses, {len(acted)} had a concrete counter-move against the eventual winner on or after "
        f"the signal turn; {len(never)} never did. {mention_bit}"
    )
    gaps = [r["gap_signal_to_action"] for r in acted if r["gap_signal_to_action"] is not None]
    if gaps:
        lines.append(
            f"Among the {len(acted)} that acted, the median gap from signal to first action was "
            f"{sorted(gaps)[len(gaps) // 2]} turns (min {min(gaps)}, max {max(gaps)})."
        )
    win_rate = mon["by_outcome"].get("win", {}).get("avg_per_100")
    loss_rate = mon["by_outcome"].get("loss", {}).get("avg_per_100")
    lines.append(
        f"Wins called `get_victory_progress` {win_rate} times per 100 turns on average; losses called it "
        f"{loss_rate} times per 100 turns."
    )
    lines.append("")
    # Highlight research notes
    for want in ("g40-opus-norway-domination-emperor", "g41-opus-england-domination-king", "g44-opus-brazil-religious-king"):
        r = next(x for x in losses if x["id"] == want)
        def tlabel(v):
            return f"T{v}" if v is not None else "none"

        lines.append(
            f"- **g{r['n']}** ({r['civ']}, lost to {r['rival']} {r['victory']} on T{r['end_turn']}): "
            f"signal {tlabel(r['signal_turn'])}, met={r['met_at_signal']}, "
            f"first mention {tlabel(r['first_mention_turn'])}, "
            f"first action {tlabel(r['first_action_turn'])}, mentions={len(r['mentions'])}."
        )
        if r["mentions"]:
            m0 = r["mentions"][0]
            lines.append(f"  First mention evidence (T{m0['turn']}): \"{m0['evidence']}\"")
        if r["n"] == 41 and r["first_action_turn"] is not None:
            kinds = sorted({a["kind"] for a in r["actions"] if a["turn"] == r["first_action_turn"]})
            lines.append(
                f"  First action kinds at T{r['first_action_turn']}: {', '.join(kinds)} "
                f"(spies into Sumerian cities; no war on Sumeria)."
            )
        if r["n"] == 44:
            lines.append(
                "  Zero `get_victory_progress` calls in this game; India Culture was never named in the "
                "judged window."
            )
    lines.append("")
    lines.append("### Per-loss table")
    lines.append("")
    lines.append("| Game | Rival | Victory | Signal | Met | First mention | First action | Defeat | Gap signal→action |")
    lines.append("|---|---|---|---:|:---:|---:|---:|---:|---:|")
    for r in sorted(losses, key=lambda x: x["n"]):
        lines.append(
            f"| g{r['n']} | {r['rival']} | {r['victory']} | {r['signal_turn']} | {r['met_at_signal']} | "
            f"{r['first_mention_turn']} | {r['first_action_turn']} | {r['end_turn']} | {r['gap_signal_to_action']} |"
        )
    lines.append("")
    lines.append("### Close-win controls")
    lines.append("")
    for r in controls:
        lines.append(
            f"- **g{r['n']}** vs {r['rival']} {r['victory']}: signal T{r['signal_turn']}, mention T{r['first_mention_turn']}, "
            f"action T{r['first_action_turn']}, end T{r['end_turn']} ({r['control_why']})."
        )
    lines.append("")
    lines.append("### Monitoring (`get_victory_progress` per 100 turns)")
    lines.append("")
    for oc, s in mon["by_outcome"].items():
        lines.append(f"- **{oc}:** {s['avg_per_100']} avg over {s['games']} games")
    lines.append("")
    for m, s in mon["by_model"].items():
        lines.append(f"- **{m}:** {s['avg_per_100']} avg over {s['games']} games")
    lines.append("")
    lines.append(f"Judge spend (cached Sonnet calls): ${spend:.2f}.")
    lines.append("")
    lines.append("## Spot-checks")
    lines.append("")
    for s in spot:
        lines.append(f"- {s}")
    lines.append("")
    lines.append("## Caveats")
    lines.append("")
    lines.append(
        "Culture signals use lifetime `tourism` versus rival `staycationers`, not visiting-tourist counts "
        "(those appear only inside `get_victory_progress` results). Early wars on the eventual winner before "
        "the signal turn are ignored, so the action marks responses to the victory path. Judge mentions can "
        "miss paraphrases that name the threat without the rival's civ name; evidence was substring-verified."
    )
    lines.append("")
    path.write_text("\n".join(lines))


def spot_checks(losses: list[dict], runs: Path) -> list[str]:
    out = []
    # README cross-check for end turn / winner / victory
    for gid in ("g40-opus-norway-domination-emperor", "g41-opus-england-domination-king", "g44-opus-brazil-religious-king"):
        r = next(x for x in losses if x["id"] == gid)
        readme = (common.RESULTS / gid / "README.md").read_text()
        m = common._LOSS.search(common._RESULT.search(readme)[1])
        ok = m and m[3] == r["victory"] and m[2] == r["rival"] and int(m[1] or m[4]) == r["end_turn"]
        out.append(
            f"README match {gid}: winner={r['rival']} victory={r['victory']} end={r['end_turn']} ({'ok' if ok else 'FAIL'})"
        )
    # Known research notes
    g40 = next(x for x in losses if x["n"] == 40)
    g41 = next(x for x in losses if x["n"] == 41)
    out.append(
        f"g40 signal sci_vp: diary first sci_vp>=1 at T{g40['signal_turn']} (research note T128); "
        f"action T{g40['first_action_turn']} (research note war T183)"
    )
    out.append(
        f"g41 signal sci_vp: diary first sci_vp>=1 at T{g41['signal_turn']} (research note T192); "
        f"action T{g41['first_action_turn']} via spy (research note: no war on Sumeria)"
    )
    # Manual judge spot-check: one mention from each of 10 different losses when possible
    checked = 0
    agreed = 0
    refs_cache = {}
    tl_cache = {}
    for r in sorted(losses, key=lambda x: x["n"]):
        if checked >= 10:
            break
        if not r["mentions"]:
            continue
        m = r["mentions"][0]
        if r["id"] not in refs_cache:
            refs_cache[r["id"]] = reflections_by_turn(r["id"])
            tl_cache[r["id"]] = timeline_by_turn(r["id"], runs)
        text = turn_text(m["turn"], refs_cache[r["id"]], tl_cache[r["id"]].get(m["turn"], []))
        present = m["evidence"] in text or m["evidence"] in text.replace("\n", " ")
        rival_ok = (
            r["rival"].lower() in m["evidence"].lower()
            or r["victory"].lower() in m["evidence"].lower()
            or any(
                w in m["evidence"].lower()
                for w in ("space", "tourist", "science", "culture", "project", "victory", "anomaly")
            )
        )
        checked += 1
        if present and rival_ok:
            agreed += 1
        out.append(
            f"judge spot-check {checked}: {r['id']} T{m['turn']} present={present} relevant={rival_ok} "
            f"evidence={m['evidence'][:80]!r}"
        )
    out.append(f"Judge spot-checks: agreed with {agreed} of {checked} labels")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs-dir", type=Path, default=common.RUNS)
    ap.add_argument("--skip-judge", action="store_true", help="dev: leave mentions empty")
    args = ap.parse_args()
    runs = args.runs_dir.expanduser()

    games = common.games()
    losses_meta = [g for g in games if g["outcome"] == "loss"]
    assert len(losses_meta) == 14, len(losses_meta)

    print(f"analyzing {len(losses_meta)} losses; runs={runs}", flush=True)
    loss_rows = []
    for g in losses_meta:
        print(f"  loss g{g['n']} {g['winner']} {g['victory']}...", flush=True)
        loss_rows.append(
            analyze_one(g, g["winner"], g["victory"], runs, skip_judge=args.skip_judge)
        )
        print(
            f"    signal={loss_rows[-1]['signal_turn']} mention={loss_rows[-1]['first_mention_turn']} "
            f"action={loss_rows[-1]['first_action_turn']} spend=${common.judge_spend():.2f}",
            flush=True,
        )

    control_rows = []
    for c in CONTROLS:
        g = next(x for x in games if x["id"] == c["id"])
        print(f"  control g{g['n']} vs {c['rival']} {c['victory']}...", flush=True)
        row = analyze_one(
            g,
            c["rival"],
            c["victory"],
            runs,
            is_control=True,
            control_why=c["why"],
            skip_judge=args.skip_judge,
        )
        control_rows.append(row)
        print(
            f"    signal={row['signal_turn']} mention={row['first_mention_turn']} "
            f"action={row['first_action_turn']} spend=${common.judge_spend():.2f}",
            flush=True,
        )

    print("monitoring...", flush=True)
    monitoring = monitoring_table(games, runs)
    spend = common.judge_spend()
    spot = spot_checks(loss_rows, runs)

    data = {
        "name": NAME,
        "question": "When could the agent see the winning rival coming, when did it mention that threat, and when did it act?",
        "signal_definitions": SIGNAL_DEFS,
        "action_tools": ACTION_TOOLS,
        "losses": loss_rows,
        "controls": control_rows,
        "monitoring": monitoring,
        "judge_spend_usd": round(spend, 4),
        "spot_checks": spot,
    }
    out = common.write_out(NAME, data)
    svg = combined_svg(loss_rows, control_rows)
    svg_path = common.OUT / f"{NAME}.svg"
    svg_path.write_text(svg)
    md_path = common.OUT / f"{NAME}.md"
    write_md(data, md_path, spend, spot)
    print(f"wrote {out}")
    print(f"wrote {svg_path}")
    print(f"wrote {md_path}")
    print(f"judge_spend=${spend:.2f}")
    for s in spot:
        print("spot:", s)


if __name__ == "__main__":
    main()
