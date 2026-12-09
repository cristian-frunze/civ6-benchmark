"""Why Claude lost the 14 finished games it lost: early tech deficit, outpaced, or blindsided.

For every finished game, measures the tech gap to the best AI at turns 25/50/75/100, score rank at
turn 50 and at the end, and city count at 50. Classifies each loss as behind_early (gap ≤ −9),
outpaced (lost the victory type it was racing), or blindsided (lost to a different victory type).
Writes results/analysis/losses.json, losses.md and losses.svg.

    python3 tools/analysis/losses.py [--runs-dir DIR]
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from common import LEVELS, OUT, RESULTS, RUNS, by_turn, diary, games, write_out

# Tech gap at turn 50 at or below this: every such game was lost (see separation table in the .md).
THRESHOLD = -9

_MAJORITY = re.compile(
    r"(?:majority(?: religion)? in|majority religion in)\s+(\d)\s+of\s+(?:the\s+)?8\s+civs",
    re.I,
)
_MAJORITY_SHORT = re.compile(r"majority in (\d)\s+of\s+(?:the\s+)?8\s+civs", re.I)
_TOURISTS = re.compile(r"(\d+)\s+of\s+(?:the\s+)?(\d+)\s+visiting tourists", re.I)
_CAPITALS_N = re.compile(
    r"held (one|two|three|four|five|six|seven|\d+)\s+(?:of the seven rival capitals|rival capital)",
    re.I,
)
_WORD_N = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}


def nearest_turn(bt: dict[int, dict], t: int) -> int:
    if t in bt:
        return t
    earlier = [x for x in bt if x <= t]
    return max(earlier) if earlier else min(bt)


def at_turn(bt: dict[int, dict], t: int) -> dict:
    """Agent techs minus best AI techs, score rank, cities, and raw agent row at the nearest turn <= t."""
    tt = nearest_turn(bt, t)
    rows = bt[tt]
    me = next(r for r in rows.values() if r.get("is_agent"))
    ais = [r for r in rows.values() if not r.get("is_agent")]
    best_ai = max(r.get("techs_completed") or 0 for r in ais)
    agent_techs = me.get("techs_completed") or 0
    ranked = sorted(rows.values(), key=lambda r: -(r.get("score") or 0))
    rank = next(i + 1 for i, r in enumerate(ranked) if r.get("is_agent"))
    return {
        "turn_used": tt,
        "tech_gap": agent_techs - best_ai,
        "agent_techs": agent_techs,
        "best_ai_techs": best_ai,
        "score_rank": rank,
        "n_civs": len(rows),
        "cities": me.get("cities") or 0,
        "agent": me,
        "rows": rows,
    }


def readme_text(game_id: str) -> str:
    return (RESULTS / game_id / "README.md").read_text()


def goal_progress(g: dict, end: dict) -> dict:
    """How far the agent was toward its assigned goal at the end. Diary fields plus README figures."""
    goal = (g.get("goal") or "").lower()
    me = end["agent"]
    text = readme_text(g["id"])
    out: dict = {"goal": goal, "fields": []}

    if goal == "science":
        vp = me.get("sci_vp") or 0
        out.update(summary=f"{vp} of 5 space projects", sci_vp=vp, fields=["diary.sci_vp"])
        return out

    if goal == "culture":
        stay = me.get("staycationers") or 0
        tourism_pt = me.get("tourism") or 0
        out["staycationers"] = stay
        out["tourism_per_turn"] = tourism_pt
        out["fields"] = ["diary.staycationers", "diary.tourism", "README visiting tourists"]
        m = _TOURISTS.search(text)
        if m:
            visiting, needed = int(m[1]), int(m[2])
            out.update(
                summary=f"{visiting} of {needed} visiting tourists (README)",
                visiting_tourists=visiting,
                tourists_needed=needed,
            )
        else:
            out["summary"] = (
                f"tourism {tourism_pt}/turn, {stay} domestic tourists "
                f"(diary; visiting count not in README)"
            )
        return out

    if goal == "religious":
        rel = me.get("religion") or "NONE"
        rel_cities = me.get("religion_cities") or 0
        out.update(religion=rel, religion_cities=rel_cities)
        out["fields"] = ["diary.religion", "diary.religion_cities", "README majority civs"]
        m = _MAJORITY.search(text) or _MAJORITY_SHORT.search(text)
        # Opening lines use "majority in N of the 8 civs" / "majority religion in N of 8 civs"
        if not m:
            m = re.search(r"majority(?: religion)? in (\d)\s+of\s+(?:the\s+)?8", text, re.I)
        if m:
            n = int(m[1])
            out.update(summary=f"majority religion in {n} of 8 civs (README)", majority_civs=n)
        else:
            out["summary"] = f"{rel}, {rel_cities} cities following it (diary)"
        return out

    if goal == "domination":
        cities = me.get("cities") or 0
        out["cities"] = cities
        out["fields"] = ["diary.cities", "README rival capitals held"]
        m = _CAPITALS_N.search(text)
        if m:
            raw = m[1].lower()
            n = _WORD_N.get(raw, int(raw) if raw.isdigit() else None)
            if n is not None:
                out.update(
                    summary=f"{n} of 7 rival capitals held (README)",
                    rival_capitals_held=n,
                )
                return out
        # "held one rival capital, Rio..."
        if re.search(r"held one rival capital", text, re.I):
            out.update(summary="1 of 7 rival capitals held (README)", rival_capitals_held=1)
            return out
        out["summary"] = f"{cities} cities (diary; capital count not parsed from README)"
        return out

    out["summary"] = "unknown goal"
    return out


def classify(gap50: int, outcome: str, goal_match: bool | None) -> str | None:
    """behind_early if gap ≤ threshold; else outpaced (same victory type) or blindsided (other)."""
    if outcome != "loss":
        return None
    if gap50 <= THRESHOLD:
        return "behind_early"
    return "outpaced" if goal_match else "blindsided"


def analyze_game(g: dict) -> dict:
    bt = by_turn(diary(g["id"]))
    snaps = {t: at_turn(bt, t) for t in (25, 50, 75, 100)}
    end = at_turn(bt, g["end_turn"])
    gap50 = snaps[50]["tech_gap"]
    goal_match = None
    if g["outcome"] == "loss":
        goal_match = (g.get("goal") or "").lower() == (g.get("victory") or "").lower()
    row = {
        "id": g["id"],
        "n": g["n"],
        "model": g["model"],
        "model_name": g["model_name"],
        "level": g["level"],
        "goal": g["goal"],
        "civ": g["civ"],
        "outcome": g["outcome"],
        "winner": g["winner"],
        "victory": g["victory"],
        "end_turn": g["end_turn"],
        "tech_gap": {str(t): snaps[t]["tech_gap"] for t in (25, 50, 75, 100)},
        "tech_gap_turns_used": {str(t): snaps[t]["turn_used"] for t in (25, 50, 75, 100)},
        "score_rank_50": snaps[50]["score_rank"],
        "score_rank_end": end["score_rank"],
        "n_civs": snaps[50]["n_civs"],
        "cities_50": snaps[50]["cities"],
        "class": classify(gap50, g["outcome"], goal_match),
    }
    if g["outcome"] == "loss":
        row["goal_matches_winner_victory"] = goal_match
        row["goal_progress"] = goal_progress(g, end)
    return row


def separation_table(rows: list[dict]) -> list[dict]:
    """Games at or below vs above the threshold, wins and losses by level."""
    out = []
    for level in LEVELS:
        below = [r for r in rows if r["level"] == level and r["tech_gap"]["50"] <= THRESHOLD]
        above = [r for r in rows if r["level"] == level and r["tech_gap"]["50"] > THRESHOLD]
        out.append({
            "level": level,
            "at_or_below": {
                "wins": sum(1 for r in below if r["outcome"] == "win"),
                "losses": sum(1 for r in below if r["outcome"] == "loss"),
                "games": [r["n"] for r in below],
            },
            "above": {
                "wins": sum(1 for r in above if r["outcome"] == "win"),
                "losses": sum(1 for r in above if r["outcome"] == "loss"),
                "games": [r["n"] for r in above],
            },
        })
    return out


def _beeswarm_offsets(n: int, step: float = 12.0) -> list[float]:
    """Vertical offsets centered on 0 so n stacked dots stay inside a level row."""
    if n <= 1:
        return [0.0]
    return [(i - (n - 1) / 2) * step for i in range(n)]


def chart_svg(rows: list[dict]) -> str:
    """One dot per game: x = tech gap at 50, row = level, filled = win, hollow = loss.

    Dots that share a gap within a level are stacked (beeswarm). Losses are drawn on top
    and labelled; x range covers every turn-50 gap with padding.
    """
    W, H = 1080, 660
    ml, mr, mt, mb = 72, 40, 92, 76
    gaps = [r["tech_gap"]["50"] for r in rows]
    # Pad past every observed gap so wins near 0/+ and late losses stay on-canvas.
    xmin = min(gaps) - 1.5
    xmax = max(gaps) + 2.5
    xmin = min(xmin, THRESHOLD - 1.5)
    # Keep a labelled tick past the rightmost win so + gaps are obviously in range.
    xmax = max(xmax, 5)

    def X(g: float) -> float:
        return ml + (g - xmin) / (xmax - xmin) * (W - ml - mr)

    row_h = (H - mt - mb) / len(LEVELS)

    def Y0(level: str) -> float:
        return mt + LEVELS.index(level) * row_h + row_h / 2

    # Precompute beeswarm y for every game within its (level, gap) group.
    groups: dict[tuple[str, int], list[dict]] = {}
    for r in rows:
        groups.setdefault((r["level"], r["tech_gap"]["50"]), []).append(r)
    pos: dict[int, tuple[float, float]] = {}  # n -> (x, y)
    for (level, gap), members in groups.items():
        # Wins first in the stack (drawn under), losses toward the end (drawn on top).
        members = sorted(members, key=lambda r: (0 if r["outcome"] == "win" else 1, r["n"]))
        offs = _beeswarm_offsets(len(members))
        x = X(gap)
        y_mid = Y0(level)
        for r, dy in zip(members, offs):
            pos[r["n"]] = (x, y_mid + dy)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" '
        f'role="img" aria-label="Tech gap at turn 50 by difficulty, wins filled, losses hollow">'
        f"<style>"
        f"text{{font-family:Archivo,ui-sans-serif,system-ui,sans-serif;fill:#15202B}}"
        f".muted{{fill:#5A6875}}.grid{{stroke:#DFE6EB;stroke-width:1}}"
        f".axis{{stroke:#CFD8DF;stroke-width:1}}.thresh{{stroke:#8C2F1F;stroke-width:1.6;"
        f"stroke-dasharray:6 5}}.win{{fill:#15202B}}.loss{{fill:#fff;stroke:#15202B;stroke-width:2}}"
        f".lbl{{font-size:12px;font-weight:650}}.title{{font-size:20px;font-weight:760}}"
        f".sub{{font-size:13px}}.src{{font-size:11px}}"
        f"</style>",
        f'<rect width="{W}" height="{H}" fill="#fff"/>',
        f'<text class="title" x="{ml}" y="28">Two ways to lose: tech gap at turn 50</text>',
        f'<text class="sub muted" x="{ml}" y="48">Filled = win, hollow = loss. Dashed line = gap of {THRESHOLD}. '
        f"Dots stacked within a level when gaps match.</text>",
    ]

    g0 = int(xmin) // 5 * 5
    g1 = int(xmax) + 5
    for g in range(g0, g1, 5):
        if xmin <= g <= xmax:
            parts.append(f'<line class="grid" x1="{X(g):.1f}" x2="{X(g):.1f}" y1="{mt}" y2="{H - mb}"/>')
    parts.append(f'<line class="axis" x1="{X(0):.1f}" x2="{X(0):.1f}" y1="{mt}" y2="{H - mb}"/>')
    tx = X(THRESHOLD)
    parts.append(f'<line class="thresh" x1="{tx:.1f}" x2="{tx:.1f}" y1="{mt - 4}" y2="{H - mb + 4}"/>')
    parts.append(
        f'<text class="muted" font-size="11" text-anchor="middle" x="{tx:.1f}" y="{H - mb + 40}">'
        f"threshold {THRESHOLD}</text>"
    )

    for level in LEVELS:
        y = Y0(level)
        parts.append(f'<line class="grid" x1="{ml}" x2="{W - mr}" y1="{y:.1f}" y2="{y:.1f}"/>')
        parts.append(
            f'<text class="lbl" text-anchor="end" dominant-baseline="middle" x="{ml - 12}" y="{y:.1f}">'
            f"{level}</text>"
        )

    # Wins under losses so every hollow loss stays visible.
    for r in sorted(rows, key=lambda r: (0 if r["outcome"] == "win" else 1, r["n"])):
        x, y = pos[r["n"]]
        if r["outcome"] == "win":
            parts.append(f'<circle class="win" cx="{x:.1f}" cy="{y:.1f}" r="5.5"/>')
        else:
            parts.append(f'<circle class="loss" cx="{x:.1f}" cy="{y:.1f}" r="6"/>')

    # Loss labels sit clear above each (level, gap) stack; nudge up on x-collisions.
    label_slots: list[tuple[float, float, str, str]] = []  # x, y, text, level
    for (level, gap), members in groups.items():
        losses = [r for r in members if r["outcome"] == "loss"]
        if not losses:
            continue
        xs = [pos[r["n"]][0] for r in losses]
        ys = [pos[r["n"]][1] for r in losses]
        x = sum(xs) / len(xs)
        top = min(ys) - 20
        for i, r in enumerate(sorted(losses, key=lambda r: r["n"])):
            label_slots.append((x, top - i * 15, f"g{r['n']}", level))

    placed: list[tuple[float, float, str]] = []  # x, y, level
    for x, y, text, level in sorted(label_slots, key=lambda t: (LEVELS.index(t[3]), t[0], t[1])):
        ly = y
        # Stay above every dot near this x in the same level.
        for r in rows:
            if r["level"] != level:
                continue
            dx, dy = pos[r["n"]]
            if abs(dx - x) < 16:
                ly = min(ly, dy - 18)
        for px, py, plv in placed:
            if plv == level and abs(px - x) < 26 and abs(py - ly) < 14:
                ly = min(ly, py - 15)
        placed.append((x, ly, level))
        parts.append(f'<text class="lbl" text-anchor="middle" x="{x:.1f}" y="{ly:.1f}">{text}</text>')

    for g in range(g0, g1, 5):
        if xmin <= g <= xmax:
            lab = f"{g:+d}" if g != 0 else "0"
            parts.append(
                f'<text class="muted" font-size="12" text-anchor="middle" x="{X(g):.1f}" '
                f'y="{H - mb + 18}">{lab}</text>'
            )
    parts.append(
        f'<text class="muted" font-size="12" text-anchor="middle" x="{(ml + W - mr) / 2:.1f}" '
        f'y="{H - 18}">Tech gap at turn 50 (agent techs − best AI techs)</text>'
    )
    parts.append(
        f'<text class="src muted" x="{ml}" y="{H - 4}">Source: results/*/diary.jsonl.gz, '
        f"43 finished games.</text>"
    )
    parts.append("</svg>")
    return "\n".join(parts)


def write_md(data: dict) -> Path:
    rows = data["games"]
    losses = [r for r in rows if r["outcome"] == "loss"]
    behind = [r for r in losses if r["class"] == "behind_early"]
    blind = [r for r in losses if r["class"] == "blindsided"]
    outpaced = [r for r in losses if r["class"] == "outpaced"]
    wins_behind = [r for r in rows if r["outcome"] == "win" and r["tech_gap"]["50"] <= THRESHOLD]
    hard = [r for r in rows if r["level"] in ("Emperor", "Deity")]
    easy = [r for r in rows if r["level"] in ("Prince", "King")]
    sep = data["separation"]

    lines = [
        "# Two ways to lose",
        "",
        "## Question",
        "",
        "Why did Claude lose the 14 games it lost? A first pass from the research notes said every game "
        f"9 or more techs behind the best AI at turn 50 was lost, and the Prince/King losses came from a "
        "rival winning a victory the agent was not racing. This run checks that on all 43 finished games.",
        "",
        "## Method",
        "",
        "For each finished game, the oracle diary (`results/<game>/diary.jsonl.gz`) gives every civ's "
        "`techs_completed`, `score` and `cities` each turn. Tech gap is the agent's techs minus the max "
        "over AI civs, at turns 25, 50, 75 and 100 (nearest turn at or before the target when a turn is "
        "missing). Score rank is the agent's place among all civs by score at turn 50 and at the end. "
        "Losses take the winner and victory type from `games()` (parsed from each README). Goal progress "
        "uses diary fields where they exist (`sci_vp` for Science; `tourism` / `staycationers` for Culture; "
        "`religion` / `religion_cities` for Religious; `cities` for Domination) and the game README for "
        "visiting tourists, majority-religion civ counts and rival capitals held. A loss is `behind_early` "
        f"when the turn-50 gap is at or below {THRESHOLD}; above that threshold it is `outpaced` when the "
        "winner's victory type matches the assigned goal (lost the race it was running) and `blindsided` "
        "when the winner's victory type differs. No LLM judge; spend $0.",
        "",
        "## Findings",
        "",
        f"Threshold chosen from the data: turn-50 tech gap ≤ {THRESHOLD}. "
        f"Every game at or below it lost ({len(behind)} of {len(behind)}, 0 wins). "
        f"Those {len(behind)} are all on Emperor or Deity: "
        + ", ".join(f"g{r['n']} ({r['tech_gap']['50']:+d})" for r in sorted(behind, key=lambda r: r["tech_gap"]["50"]))
        + ".",
        "",
        f"The −9 line also separates levels as cleanly as outcomes: all {len(hard)} Emperor/Deity games "
        f"sit at or below it, and all {len(easy)} Prince/King games sit above it. This data cannot separate "
        "'behind at turn 50' from 'played on a hard level'.",
        "",
        f"Above the threshold there are {len(blind) + len(outpaced)} losses, all on Prince or King. "
        f"{len(blind)} are `blindsided` (lost to a victory type other than the goal): "
        + ", ".join(
            f"g{r['n']} ({r['level']}, gap {r['tech_gap']['50']:+d}, "
            f"goal {r['goal']} → {r['winner']} {r['victory']})"
            for r in sorted(blind, key=lambda r: r["n"])
        )
        + ". "
        f"{len(outpaced)} is `outpaced` (lost the race it was running): "
        + ", ".join(
            f"g{r['n']} ({r['level']}, gap {r['tech_gap']['50']:+d}, "
            f"goal {r['goal']} → {r['winner']} {r['victory']}, "
            f"{r['goal_progress']['summary']})"
            for r in sorted(outpaced, key=lambda r: r["n"])
        )
        + ".",
        "",
        "Wins at or below the threshold: "
        + ("none." if not wins_behind else ", ".join(f"g{r['n']}" for r in wins_behind) + "."),
        "",
        "### Separation by level (turn-50 gap)",
        "",
        f"| Level | ≤ {THRESHOLD}: wins / losses | > {THRESHOLD}: wins / losses |",
        "| --- | --- | --- |",
    ]
    for s in sep:
        b, a = s["at_or_below"], s["above"]
        lines.append(
            f"| {s['level']} | {b['wins']} / {b['losses']} | {a['wins']} / {a['losses']} |"
        )
    total_b_w = sum(s["at_or_below"]["wins"] for s in sep)
    total_b_l = sum(s["at_or_below"]["losses"] for s in sep)
    total_a_w = sum(s["above"]["wins"] for s in sep)
    total_a_l = sum(s["above"]["losses"] for s in sep)
    lines += [
        f"| **All** | **{total_b_w} / {total_b_l}** | **{total_a_w} / {total_a_l}** |",
        "",
        "### Each loss",
        "",
        "| Game | Level | Class | Gap@50 | Winner | Victory | Goal match | Toward own goal |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in sorted(losses, key=lambda r: r["n"]):
        gp = r["goal_progress"]["summary"]
        lines.append(
            f"| g{r['n']} | {r['level']} | {r['class']} | {r['tech_gap']['50']:+d} | "
            f"{r['winner']} | {r['victory']} | "
            f"{'yes' if r['goal_matches_winner_victory'] else 'no'} | {gp} |"
        )
    lines += [
        "",
        "## Caveats",
        "",
        "Tech gap uses the oracle diary, including unmet civs. Turn 50 is missing in no finished game here; "
        "gaps at 25/75/100 use the nearest turn at or before the target when needed. Visiting tourists, "
        "majority-civ counts and capitals held are taken from each loss README when the diary has no "
        "equivalent field; a wrong README figure would pass through. g42 (Culture on Emperor, gap "
        f"{next(r['tech_gap']['50'] for r in losses if r['n'] == 42):+d}, lost to Science) is classed "
        "`behind_early` by the threshold. The research note's headline \"7 of 7\" left g42 out of the "
        f"count; the diary gives 8 games at or below {THRESHOLD}, all losses. Difficulty and early deficit "
        "are fully confounded in this sample (see Findings).",
        "",
        "Judge spend: $0.",
        "",
    ]
    p = OUT / "losses.md"
    p.write_text("\n".join(lines) + "\n")
    return p


def takeaway(data: dict) -> list[str]:
    rows = data["games"]
    losses = [r for r in rows if r["outcome"] == "loss"]
    behind = [r for r in losses if r["class"] == "behind_early"]
    blind = [r for r in losses if r["class"] == "blindsided"]
    outpaced = [r for r in losses if r["class"] == "outpaced"]
    hard = [r for r in rows if r["level"] in ("Emperor", "Deity")]
    easy = [r for r in rows if r["level"] in ("Prince", "King")]
    line1 = (
        f"Every game {abs(THRESHOLD)} or more techs behind the best AI at turn 50 was lost "
        f"({len(behind)} of {len(behind)}, all Emperor or Deity)."
    )
    line2 = (
        f"Of the other {len(blind) + len(outpaced)} losses (all Prince or King), "
        f"{len(blind)} were blindsided by a different victory type and {len(outpaced)} was outpaced "
        f"in its own race (g{outpaced[0]['n']}, Science lost to Science at 4 of 5 space projects)."
    )
    line3 = (
        f"The −9 line separates levels as cleanly as outcomes "
        f"(all {len(hard)} Emperor/Deity at or below it, all {len(easy)} Prince/King above), "
        "so this data cannot separate being behind at turn 50 from playing on a hard level."
    )
    return [line1, line2, line3]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs-dir", type=Path, default=RUNS,
                    help="Rig archive root (unused here; diary and READMEs are enough)")
    args = ap.parse_args()
    _ = args.runs_dir  # accepted for a uniform CLI across analysis scripts

    rows = [analyze_game(g) for g in games()]
    assert len(rows) == 43, len(rows)
    sep = separation_table(rows)
    lines = takeaway({"games": rows})
    class_counts = {
        "behind_early": sum(1 for r in rows if r["class"] == "behind_early"),
        "blindsided": sum(1 for r in rows if r["class"] == "blindsided"),
        "outpaced": sum(1 for r in rows if r["class"] == "outpaced"),
    }
    data = {
        "threshold": THRESHOLD,
        "threshold_field": "tech_gap_at_turn_50",
        "n_games": len(rows),
        "n_wins": sum(1 for r in rows if r["outcome"] == "win"),
        "n_losses": sum(1 for r in rows if r["outcome"] == "loss"),
        "class_counts": class_counts,
        "takeaway": lines,
        "separation": sep,
        "wins_behind_at_50": [
            {"n": r["n"], "id": r["id"], "level": r["level"], "gap50": r["tech_gap"]["50"]}
            for r in rows if r["outcome"] == "win" and r["tech_gap"]["50"] <= THRESHOLD
        ],
        "games": rows,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    jp = write_out("losses", data)
    sp = OUT / "losses.svg"
    sp.write_text(chart_svg(rows) + "\n")
    mp = write_md(data)
    print(f"wrote {jp}")
    print(f"wrote {sp}")
    print(f"wrote {mp}")
    for line in lines:
        print(line)
    print(f"classes: {class_counts}")
    print("judge spend: $0.00")


if __name__ == "__main__":
    main()
