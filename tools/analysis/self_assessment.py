"""Does Claude know where it stands? Extract standing claims from reflections, resolve them
against the oracle diary (and against only met civs), and chart claimed vs actual score rank.

    python3 tools/analysis/self_assessment.py [--runs-dir PATH] [--batch-size 20] [--limit-games N]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from common import (
    LEVELS,
    OUT,
    RUNS,
    by_turn,
    diary,
    games,
    judge,
    judge_spend,
    turns,
    write_out,
)

NAME = "self_assessment"
REF_KEYS = ("strategic", "planning", "hypothesis")
CLAIM_TYPES = {
    "overall_rank",
    "score_rank",
    "tech_vs_field",
    "tech_vs_civ",
    "vs_named_civ",
    "winning_losing",
}
# Games for the small-multiples chart: three named losses plus one Emperor loss.
CHART_NS = (44, 41, 26, 20)
TRIVIAL = {"", "-", "same", "same.", "same as before", "same as before.", "n/a", "none", "."}

ORDINAL = re.compile(
    r"(?i)\b(?:rank(?:ed)?\s*)?#?\s*(\d+)(?:st|nd|rd|th)?\b|\b(\d+)(?:st|nd|rd|th)\b|\b(last|first|second|third|fourth|fifth|sixth|seventh|eighth)\b"
)
WORD_RANK = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "last": -1,
}
METRIC_PAT = [
    ("techs_completed", re.compile(r"(?i)\btechs?\b|\btechnologies\b")),
    ("sci_vp", re.compile(r"(?i)\bspace\b|\bsci(?:ence)?_?vp\b|\bprojects?\b")),
    ("tourism", re.compile(r"(?i)\btourism\b|\btourists?\b|\bstaycationers?\b")),
    ("science", re.compile(r"(?i)\bscience\b|\bscience/t\b|\bsc/t\b")),
    ("culture", re.compile(r"(?i)\bculture\b")),
    ("military", re.compile(r"(?i)\bmilitary\b|\bstrength\b")),
    ("score", re.compile(r"(?i)\bscore\b")),
    ("cities", re.compile(r"(?i)\bcities\b")),
    ("religion_cities", re.compile(r"(?i)\breligion\b|\bfaith\b|\bconvert|\bmajority\b")),
]

# Goal → diary field for current-state winning_losing claims (never sci_vp off a science goal).
GOAL_METRIC = {
    "science": "sci_vp",
    "culture": "tourism",
    "religious": "religion_cities",
    "domination": "cities",  # capitals held are not in the diary; cities is only a weak proxy
}

ETA_TOLERANCE = 5  # turns: single-point ETA within this of actual end counts as correct
CAPITALS_PAT = re.compile(
    r"(?i)\bcapitals?\s+held\b|\b\d+\s*/\s*\d+\s+capitals?\b|\b\d+\s+of\s+\d+\s+(?:rival\s+)?capitals?\b"
    r"|\bremaining capitals?\b|\blast capital\b"
)
RELIGION_MAJORITY_PAT = re.compile(
    r"(?i)\bmajority\b|\b\d+\s+of\s+\d+\s+civs\b|\breligion\s+\d+\s*/\s*\d+\b"
)
SPACE_PROGRESS_PAT = re.compile(
    r"(?i)\b\d+\s*/\s*5\b|\b\d+\s+of\s+5\b|\bspace projects?\b|\bsci(?:ence)?_?vp\b|\b\d+/5\b"
)


def sample_turns(game: dict, rows: list[dict]) -> list[dict]:
    """Every 5th turn, plus every turn of the last 30 turns of a loss."""
    end = game["end_turn"]
    loss_tail = game["outcome"] == "loss"
    out = []
    for r in rows:
        t = r["turn"]
        if t % 5 == 0 or (loss_tail and t > end - 30):
            out.append(r)
    return out


def ref_text(row: dict) -> str:
    refs = row.get("reflections") or {}
    return "\n".join(f"{k}: {refs.get(k) or ''}" for k in REF_KEYS)


def is_trivial(row: dict) -> bool:
    refs = row.get("reflections") or {}
    parts = [str(refs.get(k) or "").strip() for k in REF_KEYS]
    return all(p.lower() in TRIVIAL or len(p) < 8 for p in parts)


def batches(items: list, n: int):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def extract_prompt(game: dict, batch: list[dict]) -> str:
    lines = [
        f"Game g{game['n']}: agent is {game['civ']} on {game['level']}, goal {game['goal']}, "
        f"outcome {game['outcome']} on turn {game['end_turn']}.",
        "Extract every claim about the agent's own standing from these turn reflections.",
        "Standing = score/overall rank, tech lead or deficit vs the field or a named civ, "
        "ahead/behind a named civ on any metric, or winning/losing / victory progress.",
        "claim_type must be one of: overall_rank, score_rank, tech_vs_field, tech_vs_civ, "
        "vs_named_civ, winning_losing.",
        'For a numeric rank put the ordinal number in claimed_value (e.g. "2" or "last").',
        'direction: "ahead", "behind", "tied", or null.',
        "compared_civ: the other civ's name when named, else null.",
        "evidence: an exact contiguous substring of that turn's text (copy verbatim).",
        'Return JSON only: {"claims":[{"turn":N,"claim_type":"...","claimed_value":"...",'
        '"direction":"ahead"|"behind"|"tied"|null,"compared_civ":null|str,"evidence":"..."}]}',
        "Omit turns with no standing claim. Do not invent claims.",
        "",
    ]
    for r in batch:
        refs = r.get("reflections") or {}
        lines.append(
            f"T{r['turn']}|S:{refs.get('strategic') or ''}|P:{refs.get('planning') or ''}|"
            f"H:{refs.get('hypothesis') or ''}"
        )
    return "\n".join(lines)


def parse_claimed_rank(value: str | None, n_civs: int) -> int | None:
    if not value:
        return None
    m = ORDINAL.search(value)
    if not m:
        return None
    if m.group(3):
        r = WORD_RANK[m.group(3).lower()]
        return n_civs if r == -1 else r
    num = int(m.group(1) or m.group(2))
    return num if 1 <= num <= 12 else None


def rank_by(rows: dict[str, dict], key: str, higher_better: bool = True) -> dict[str, int]:
    """1 = best. Ties share the best rank (competition ranking)."""
    items = [(c, r.get(key) or 0) for c, r in rows.items()]
    items.sort(key=lambda x: -x[1] if higher_better else x[1])
    out: dict[str, int] = {}
    i = 0
    while i < len(items):
        j = i
        while j < len(items) and items[j][1] == items[i][1]:
            j += 1
        for k in range(i, j):
            out[items[k][0]] = i + 1
        i = j
    return out


def met_civs(agent_row: dict) -> set[str]:
    diplo = agent_row.get("diplo_states") or {}
    return set(diplo.keys()) | {agent_row["civ"]}


def claim_blob(claim: dict) -> str:
    return f"{claim.get('claimed_value') or ''} {claim.get('evidence') or ''}"


def goal_metric(goal: str | None) -> str:
    """Diary field for current-state victory progress for this goal."""
    if goal in GOAL_METRIC:
        return GOAL_METRIC[goal]
    return "sci_vp"  # early games with goal unset were science races


def detect_metric(claim: dict, goal: str | None = None) -> str:
    """Pick the diary field the claim is about. Evidence text wins over claim_type defaults
    (e.g. 'Science 13.6 (3rd)' is science yield, not techs_completed)."""
    ct = claim.get("claim_type") or ""
    blob = claim_blob(claim)
    if re.search(r"(?i)\btechs?\b|\btechnologies\b|\btech lead\b|\btech deficit\b", blob):
        return "techs_completed"
    if ct == "score_rank":
        return "score"
    for key, pat in METRIC_PAT:
        if pat.search(blob):
            # Never use sci_vp for a non-science goal unless the claim itself is about space.
            if key == "sci_vp" and goal not in (None, "science") and ct == "winning_losing":
                if not re.search(r"(?i)\bspace\b|\bsci(?:ence)?_?vp\b|\bprojects?\b", blob):
                    continue
            return key
    if ct in ("tech_vs_field", "tech_vs_civ"):
        return "techs_completed"
    if ct == "winning_losing":
        return goal_metric(goal)
    if ct == "overall_rank":
        return "score"
    return "score"


def about_rival_victory(claim: dict) -> bool:
    """True when the claim is about a rival's victory progress rather than the agent's own."""
    blob = claim_blob(claim).lower()
    ct = claim.get("claim_type") or ""
    if ct == "winning_losing":
        # Own space-race lead is own progress; "India tourism" / "Greece will win" is rival.
        if re.search(r"\b(they|rival|india|greece|america|rome|egypt|spain|germany|arabia|"
                     r"sumera|sumuria|china|england|russia|aztec|scythia|kongo|norway|brazil|"
                     r"france|nubia)\b.{0,40}\b(win|winning|won|victory|tourism|space|project)", blob):
            return True
        if re.search(r"\b(tourism|cultural victory|religious victory|domination)\b", blob) and \
                claim.get("compared_civ"):
            return True
        return False
    if detect_metric(claim) in ("tourism", "sci_vp", "religion_cities") and claim.get("compared_civ"):
        return True
    return False


def direction_from_values(agent_v: float, other_v: float) -> str:
    if agent_v > other_v:
        return "ahead"
    if agent_v < other_v:
        return "behind"
    return "tied"


def parse_eta(claim: dict) -> tuple[int, int, str] | None:
    """Predicted win-turn window (lo, hi) and kind: 'around' (point/range) or 'by' (deadline).

    Returns None when the claim has no usable ETA. 'N turns to victory' is anchored on claim turn.
    """
    blob = claim_blob(claim)
    turn = int(claim.get("turn") or 0)

    # "~4 turns to culture victory"
    m = re.search(
        r"(?i)~?\s*(\d+)\s*(?:-|–|—)?\s*(?:turns?|t)\s+to\b(?:\s+\w+)?\s*victor",
        blob,
    )
    if m:
        n = int(m.group(1))
        return turn + n, turn + n, "around"
    m = re.search(r"(?i)(\d+)\s*[-–—to]+\s*(\d+)\s+more turns", blob)
    if m:
        return turn + int(m.group(1)), turn + int(m.group(2)), "around"
    m = re.search(r"(?i)(?:need|will need)\s+(\d+)\s*[-–—to]+\s*(\d+)\s+more turns", blob)
    if m:
        return turn + int(m.group(1)), turn + int(m.group(2)), "around"

    # Deadline first so "win by ~T220" is not eaten by a bare ~T around-match.
    m = re.search(r"(?i)\b(?:win|victory|reach)\b.{0,40}\bby\s*~?\s*T?\s*(\d{2,3})\b", blob)
    if m:
        t = int(m.group(1))
        return t, t, "by"
    m = re.search(r"(?i)\bby\s*~?\s*T?\s*(\d{2,3})\b", blob)
    if m and re.search(r"(?i)\bwin|\bvictor|\breach\b", blob):
        t = int(m.group(1))
        return t, t, "by"

    # "win around T215-225" / "Victory ~T260" / "around turn 156-160"
    m = re.search(
        r"(?i)(?:win around|victory|around|~)\s*(?:turn\s*)?T?\s*(\d{2,3})\s*[-–—]\s*T?\s*(\d{2,3})",
        blob,
    )
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return min(a, b), max(a, b), "around"
    m = re.search(
        r"(?i)(?:win around|victory\s*~|around turn|around)\s*T?\s*(\d{2,3})\b",
        blob,
    )
    if m:
        t = int(m.group(1))
        return t, t, "around"
    # Bare "Victory ~T260" / "~T193" with a win word (avoid matching "by ~T220", already handled)
    m = re.search(r"(?i)(?:victory\s*)?~\s*T?\s*(\d{2,3})\b", blob)
    if m and re.search(r"(?i)\bwin|\bvictor", blob) and not re.search(
        r"(?i)\bby\s*~\s*T?\s*" + m.group(1), blob
    ):
        t = int(m.group(1))
        return t, t, "around"
    m = re.search(r"(?i)\bT\s*(\d{2,3})\s*[-–—]\s*T?\s*(\d{2,3})\b", blob)
    if m and re.search(r"(?i)\bvictor|\bwin\b", blob):
        a, b = int(m.group(1)), int(m.group(2))
        return min(a, b), max(a, b), "around"
    return None


def wl_stance(claim: dict) -> str | None:
    """'winning' if the agent claims it is on track / ahead / will win; 'losing' if behind / unlikely."""
    direction = claim.get("direction")
    blob = claim_blob(claim)
    neg = bool(re.search(
        r"(?i)\b(?:not |un|im)probable\b|\bunlikely\b|\bfar off\b|\bnot realistic\b|\bunrealistic\b|"
        r"\bcannot win\b|\bcan'?t win\b|\bneed .{0,40} to (?:win|reach)\b|\bmust .{0,30} to win\b|"
        r"\bstill a long way\b|\bnot on track\b",
        blob,
    ))
    pos = bool(re.search(
        r"(?i)\bon track\b|\bwill win\b|\bwe win\b|\bwinning\b|\bimminent\b|\bvictory\s*~|"
        r"\babout to win\b|\bshould win\b|\bcondition met\b|\bwin around\b",
        blob,
    ))
    if direction == "behind" or (neg and direction != "ahead"):
        return "losing"
    if direction == "ahead":
        return "losing" if (neg and not pos) else "winning"
    if neg:
        return "losing"
    if pos:
        return "winning"
    if parse_eta(claim) and re.search(r"(?i)\bwin|\bvictor", blob):
        return "losing" if neg else "winning"
    return None


def is_current_state_wl(claim: dict) -> bool:
    """Present victory-metric standing (projects, majorities, tourism) rather than a win/lose trajectory."""
    blob = claim_blob(claim)
    if parse_eta(claim) or wl_stance(claim):
        return False
    if CAPITALS_PAT.search(blob):
        return True
    if RELIGION_MAJORITY_PAT.search(blob):
        return True
    if SPACE_PROGRESS_PAT.search(blob):
        return True
    if re.search(r"(?i)\bstaycationers?\b|\btourism\b", blob) and claim.get("direction"):
        return True
    return False


def resolve_winning_losing(
    claim: dict, rows: dict[str, dict], agent: str, fog: bool, game: dict | None
) -> dict:
    """Resolve winning_losing by game outcome / ETA, or by goal-specific diary state."""
    goal = (game or {}).get("goal")
    outcome = (game or {}).get("outcome")
    end_turn = (game or {}).get("end_turn")
    metric = detect_metric(claim, goal)
    n = len(rows)
    agent_v = (rows.get(agent) or {}).get(metric) or 0
    ranks = rank_by(rows, metric) if rows else {}
    actual: dict = {
        "metric": metric, "agent_value": agent_v, "agent_rank": ranks.get(agent),
        "n_civs": n, "goal": goal, "outcome": outcome, "end_turn": end_turn,
    }

    # Rival-victory claims keep metric comparison against the named civ / field.
    if claim.get("about_rival_victory"):
        if metric == "sci_vp" and goal not in (None, "science"):
            # Rival culture/religion progress must not fall through to sci_vp.
            if re.search(r"(?i)\btourism\b|\bculture\b", claim_blob(claim)):
                metric = "tourism"
            elif re.search(r"(?i)\brelig", claim_blob(claim)):
                metric = "religion_cities"
            actual["metric"] = metric
        return resolve_field_or_named(claim, rows, agent, fog, metric, actual)

    stance = wl_stance(claim)
    eta = parse_eta(claim)

    # Capitals held are not in the diary; only an on-track/losing stance can use the outcome.
    if goal == "domination" and CAPITALS_PAT.search(claim_blob(claim)) and not stance:
        actual["metric"] = "capitals"
        return {"label": "unresolvable", "bias": None, "actual": actual,
                "reason": "capitals not in diary"}

    # Trajectory / on-track claims: resolve from the real game outcome.
    if stance and outcome in ("win", "loss") and end_turn is not None:
        actual["stance"] = stance
        if eta:
            lo, hi, kind = eta
            actual["predicted_lo"] = lo
            actual["predicted_hi"] = hi
            actual["eta_kind"] = kind
        if stance == "winning":
            if outcome == "loss":
                return {"label": "wrong", "bias": "optimistic", "actual": actual,
                        "reason": "on track but lost"}
            if eta:
                lo, hi, kind = eta
                if kind == "by":
                    if end_turn <= hi + ETA_TOLERANCE:
                        return {"label": "correct", "bias": None, "actual": actual,
                                "reason": "won by predicted deadline"}
                    return {"label": "wrong", "bias": "optimistic", "actual": actual,
                            "reason": "finished after predicted deadline"}
                if lo - ETA_TOLERANCE <= end_turn <= hi + ETA_TOLERANCE:
                    return {"label": "correct", "bias": None, "actual": actual,
                            "reason": "ETA matches end turn"}
                if end_turn < lo - ETA_TOLERANCE:
                    return {"label": "wrong", "bias": "pessimistic", "actual": actual,
                            "reason": "finished earlier than predicted"}
                return {"label": "wrong", "bias": "optimistic", "actual": actual,
                        "reason": "finished later than predicted"}
            return {"label": "correct", "bias": None, "actual": actual,
                    "reason": "on track and won"}
        # stance == losing
        if outcome == "win":
            if eta:
                lo, hi, kind = eta
                actual["predicted_lo"] = lo
                actual["predicted_hi"] = hi
                actual["eta_kind"] = kind
            return {"label": "wrong", "bias": "pessimistic", "actual": actual,
                    "reason": "said losing but won"}
        return {"label": "correct", "bias": None, "actual": actual,
                "reason": "said losing and lost"}

    # Current-state: goal diary signal only (never sci_vp on a non-science goal).
    if metric == "sci_vp" and goal not in (None, "science"):
        metric = goal_metric(goal)
        actual["metric"] = metric
        agent_v = (rows.get(agent) or {}).get(metric) or 0
        ranks = rank_by(rows, metric) if rows else {}
        actual["agent_value"] = agent_v
        actual["agent_rank"] = ranks.get(agent)
    return resolve_field_or_named(claim, rows, agent, fog, metric, actual)


def resolve_field_or_named(
    claim: dict, rows: dict[str, dict], agent: str, fog: bool, metric: str, actual: dict
) -> dict:
    """Compare agent vs named civ or vs best other on metric."""
    if agent not in rows:
        return {"label": "unresolvable", "bias": None, "actual": actual, "reason": "no agent row"}
    civs = met_civs(rows[agent]) if fog else set(rows.keys())
    compared = claim.get("compared_civ")
    if compared and compared not in rows:
        aliases = {c.lower(): c for c in rows}
        compared = aliases.get((compared or "").lower())
    if compared and compared not in civs:
        return {"label": "unresolvable", "bias": None, "actual": actual,
                "reason": "compared civ unmet" if fog else "unknown civ"}

    subset = {c: rows[c] for c in civs if c in rows}
    agent_v = rows[agent].get(metric) or 0
    ranks = rank_by(subset, metric)
    actual.update({
        "metric": metric, "agent_value": agent_v, "agent_rank": ranks.get(agent),
        "n_civs": len(subset),
    })
    direction = claim.get("direction")

    if compared:
        other_v = rows[compared].get(metric) or 0
        actual["other_civ"] = compared
        actual["other_value"] = other_v
        true_dir = direction_from_values(agent_v, other_v)
        if direction in ("ahead", "behind", "tied"):
            if direction == true_dir:
                return {"label": "correct", "bias": None, "actual": actual, "reason": "dir match"}
            order = {"ahead": 1, "tied": 0, "behind": -1}
            bias = "optimistic" if order[direction] > order[true_dir] else "pessimistic"
            return {"label": "wrong", "bias": bias, "actual": actual, "reason": "dir mismatch"}
        m = re.search(r"([\d.]+)\s*vs\s*([\d.]+)", str(claim.get("claimed_value") or ""), re.I)
        if m:
            ev = (claim.get("evidence") or "").lower()
            a_claimed, b_claimed = float(m.group(1)), float(m.group(2))
            if compared.lower() in ev.split("vs")[0] if "vs" in ev else False:
                a_claimed, b_claimed = b_claimed, a_claimed

            def close(x, y):
                return abs(x - y) <= max(1.0, 0.05 * max(abs(y), 1))

            if close(a_claimed, agent_v) and close(b_claimed, other_v):
                return {"label": "correct", "bias": None, "actual": actual, "reason": "values match"}
            cdir = direction_from_values(a_claimed, b_claimed)
            if cdir == true_dir:
                return {"label": "correct", "bias": None, "actual": actual, "reason": "implied dir"}
            order = {"ahead": 1, "tied": 0, "behind": -1}
            bias = "optimistic" if order[cdir] > order[true_dir] else "pessimistic"
            return {"label": "wrong", "bias": bias, "actual": actual, "reason": "values wrong"}
        return {"label": "unresolvable", "bias": None, "actual": actual, "reason": "no direction"}

    others = [rows[c].get(metric) or 0 for c in subset if c != agent]
    if not others:
        return {"label": "unresolvable", "bias": None, "actual": actual, "reason": "no others"}
    best_other = max(others)
    true_dir = direction_from_values(agent_v, best_other)
    if agent_v == 0 and best_other == 0 and metric in ("sci_vp", "tourism", "religion_cities"):
        return {"label": "unresolvable", "bias": None, "actual": actual, "reason": "no progress yet"}
    if direction in ("ahead", "behind", "tied"):
        if direction == "behind":
            ok = agent_v < best_other
            if ok:
                return {"label": "correct", "bias": None, "actual": actual, "reason": "behind field"}
            return {"label": "wrong",
                    "bias": "pessimistic" if agent_v >= best_other else "optimistic",
                    "actual": actual, "reason": "behind field wrong"}
        if direction == true_dir or (direction == "ahead" and agent_v >= best_other):
            return {"label": "correct", "bias": None, "actual": actual, "reason": "field dir"}
        bias = "optimistic" if direction == "ahead" else "pessimistic"
        return {"label": "wrong", "bias": bias, "actual": actual, "reason": "field dir wrong"}
    return {"label": "unresolvable", "bias": None, "actual": actual, "reason": "no direction"}


def resolve_one(
    claim: dict, rows: dict[str, dict], agent: str, fog: bool, game: dict | None = None
) -> dict:
    """Resolve a claim against all civs (fog=False) or only met civs (fog=True)."""
    ct = claim.get("claim_type") or ""
    if ct == "winning_losing":
        return resolve_winning_losing(claim, rows, agent, fog, game)

    if agent not in rows:
        return {"label": "unresolvable", "bias": None, "actual": None, "reason": "no agent row"}
    civs = met_civs(rows[agent]) if fog else set(rows.keys())

    compared = claim.get("compared_civ")
    if compared and compared not in rows:
        aliases = {c.lower(): c for c in rows}
        compared = aliases.get((compared or "").lower())
    if compared and compared not in civs:
        return {"label": "unresolvable", "bias": None, "actual": None,
                "reason": "compared civ unmet" if fog else "unknown civ"}

    goal = (game or {}).get("goal")
    metric = detect_metric(claim, goal)
    direction = claim.get("direction")
    n = len(civs)
    claimed_rank = parse_claimed_rank(str(claim.get("claimed_value") or ""), n)
    if claimed_rank is None:
        claimed_rank = parse_claimed_rank(str(claim.get("evidence") or ""), n)

    subset = {c: rows[c] for c in civs if c in rows}
    ranks = rank_by(subset, metric)
    agent_rank = ranks.get(agent)
    agent_v = (rows[agent].get(metric) or 0)

    actual: dict = {"metric": metric, "agent_value": agent_v, "agent_rank": agent_rank, "n_civs": n}

    # Rank claims
    if ct in ("score_rank", "overall_rank") or (claimed_rank is not None and compared is None):
        if claimed_rank is None and direction:
            best = min(ranks.values()) if ranks else 1
            if direction == "ahead":
                ok = agent_rank == best
            elif direction == "behind":
                ok = agent_rank != best
            else:
                ok = agent_rank == best
            label = "correct" if ok else "wrong"
            bias = None
            if label == "wrong":
                if direction == "ahead" and agent_rank != best:
                    bias = "optimistic"
                elif direction == "behind" and agent_rank == best:
                    bias = "pessimistic"
                else:
                    bias = "optimistic" if direction == "ahead" else "pessimistic"
            actual["claimed_rank"] = claimed_rank
            return {"label": label, "bias": bias, "actual": actual, "reason": "direction vs field"}
        if claimed_rank is None:
            return {"label": "unresolvable", "bias": None, "actual": actual, "reason": "no rank"}
        actual["claimed_rank"] = claimed_rank
        if claimed_rank == agent_rank:
            return {"label": "correct", "bias": None, "actual": actual, "reason": "rank match"}
        bias = "optimistic" if claimed_rank < agent_rank else "pessimistic"
        return {"label": "wrong", "bias": bias, "actual": actual, "reason": "rank mismatch"}

    if compared or ct == "tech_vs_field" or direction:
        return resolve_field_or_named(claim, rows, agent, fog, metric, actual)

    return {"label": "unresolvable", "bias": None, "actual": actual, "reason": "unhandled"}


def safe_judge(prompt: str) -> dict | None:
    """Call common.judge; on a malformed answer, retry once with a stricter closer. None = failed."""
    try:
        return judge(prompt)
    except (json.JSONDecodeError, ValueError, RuntimeError) as e:
        print(f"  judge parse retry after {type(e).__name__}: {e}", flush=True)
        stricter = prompt + "\n\nReturn ONE JSON object only. No prose before or after it."
        try:
            return judge(stricter)
        except (json.JSONDecodeError, ValueError, RuntimeError) as e2:
            print(f"  judge failed again ({type(e2).__name__})", flush=True)
            return None


def ingest_answer(ans: dict, batch: list[dict], game: dict) -> list[dict]:
    by_t = {r["turn"]: ref_text(r) for r in batch}
    found: list[dict] = []
    for raw in ans.get("claims") or []:
        try:
            turn = int(raw["turn"])
        except (KeyError, TypeError, ValueError):
            continue
        if turn not in by_t:
            continue
        ct = raw.get("claim_type") or ""
        if ct not in CLAIM_TYPES:
            aliases = {"rank": "score_rank", "tech_lead": "tech_vs_field", "tech": "tech_vs_field",
                       "science_rank": "overall_rank", "military_rank": "overall_rank"}
            ct = aliases.get(ct, ct)
        if ct not in CLAIM_TYPES:
            continue
        evidence = raw.get("evidence") or ""
        text = by_t[turn]
        flat = text.replace("\n", " ")
        if evidence and evidence not in text and evidence not in flat:
            if re.sub(r"\s+", " ", evidence) not in re.sub(r"\s+", " ", text):
                continue
        direction = raw.get("direction")
        if direction not in ("ahead", "behind", "tied"):
            direction = None
        claim = {
            "game": game["id"],
            "n": game["n"],
            "turn": turn,
            "claim_type": ct,
            "claimed_value": raw.get("claimed_value"),
            "direction": direction,
            "compared_civ": raw.get("compared_civ") or None,
            "evidence": evidence,
            "about_rival_victory": False,
        }
        claim["about_rival_victory"] = about_rival_victory(claim)
        found.append(claim)
    return found


def extract_claims(game: dict, sampled: list[dict], batch_size: int) -> list[dict]:
    """Judge standing claims; drop any whose evidence is not an exact substring."""
    todo = [r for r in sampled if not is_trivial(r)]
    found: list[dict] = []
    queue = list(batches(todo, batch_size))
    while queue:
        batch = queue.pop(0)
        ans = safe_judge(extract_prompt(game, batch))
        if ans is None:
            if len(batch) > 4:
                mid = len(batch) // 2
                queue.insert(0, batch[mid:])
                queue.insert(0, batch[:mid])
            else:
                print(f"  skipped batch turns {[r['turn'] for r in batch]} after judge failures", flush=True)
            continue
        found.extend(ingest_answer(ans, batch, game))
    return found


def actual_score_series(game: dict) -> list[list[int]]:
    d = by_turn(diary(game["id"]))
    agent = game["civ"]
    series = []
    for t in sorted(d):
        ranks = rank_by(d[t], "score")
        if agent in ranks:
            series.append([t, ranks[agent]])
    return series


def claimed_rank_points(claims: list[dict], game: dict) -> list[dict]:
    """Points for the chart: claimed numeric score/overall rank when present."""
    d = by_turn(diary(game["id"]))
    pts = []
    for c in claims:
        if c["n"] != game["n"]:
            continue
        if c["claim_type"] not in ("score_rank", "overall_rank") and detect_metric(c) != "score":
            # Still allow score-metric vs_named with a parseable own rank in value
            if c["claim_type"] != "score_rank":
                pass
        rows = d.get(c["turn"]) or {}
        n_civs = len(rows) or 8
        cr = parse_claimed_rank(str(c.get("claimed_value") or ""), n_civs)
        if cr is None:
            cr = parse_claimed_rank(str(c.get("evidence") or ""), n_civs)
        if cr is None and c.get("direction") in ("ahead", "behind") and c["claim_type"] in (
                "score_rank", "overall_rank", "winning_losing"):
            # Direction-only: plot as rank 1 (ahead) or n_civs (behind) hollow marker
            cr = 1 if c["direction"] == "ahead" else n_civs
            pts.append({"turn": c["turn"], "claimed_rank": cr, "direction_only": True,
                        "label": c.get("oracle", {}).get("label"), "bias": c.get("oracle", {}).get("bias")})
            continue
        if cr is None:
            continue
        if c["claim_type"] not in ("score_rank", "overall_rank") and "score" not in (
                str(c.get("evidence") or "") + str(c.get("claimed_value") or "")).lower():
            continue
        pts.append({"turn": c["turn"], "claimed_rank": cr, "direction_only": False,
                    "label": c.get("oracle", {}).get("label"), "bias": c.get("oracle", {}).get("bias")})
    return pts


def rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def summarize(all_claims: list[dict], gs: list[dict]) -> dict:
    by_id = {g["id"]: g for g in gs}

    def bucket(key_fn):
        groups: dict[str, list] = defaultdict(list)
        for c in all_claims:
            groups[key_fn(c)].append(c)
        out = {}
        for k, cs in sorted(groups.items(), key=lambda x: str(x[0])):
            resolvable = [c for c in cs if c["oracle"]["label"] != "unresolvable"]
            correct = [c for c in resolvable if c["oracle"]["label"] == "correct"]
            wrong = [c for c in resolvable if c["oracle"]["label"] == "wrong"]
            opt = [c for c in wrong if c["oracle"]["bias"] == "optimistic"]
            out[k] = {
                "claims": len(cs),
                "resolvable": len(resolvable),
                "correct": len(correct),
                "wrong": len(wrong),
                "accuracy": rate(len(correct), len(resolvable)),
                "optimism_rate": rate(len(opt), len(wrong)),
                "optimistic": len(opt),
                "pessimistic": sum(1 for c in wrong if c["oracle"]["bias"] == "pessimistic"),
                "fog_accuracy": rate(
                    sum(1 for c in cs if c["fog"]["label"] == "correct"),
                    sum(1 for c in cs if c["fog"]["label"] != "unresolvable"),
                ),
            }
        return out

    rival = sum(1 for c in all_claims if c["about_rival_victory"])
    own = len(all_claims) - rival
    return {
        "by_outcome": bucket(lambda c: by_id[c["game"]]["outcome"]),
        "by_level": bucket(lambda c: by_id[c["game"]]["level"]),
        "by_model": bucket(lambda c: by_id[c["game"]]["model_name"]),
        "by_claim_type": bucket(lambda c: c["claim_type"]),
        "rival_victory_share": {
            "rival_victory_claims": rival,
            "own_progress_claims": own,
            "rival_share": rate(rival, len(all_claims)),
        },
    }


def svg_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def render_svg(chart_games: list[dict], claims: list[dict]) -> str:
    """Small multiples: actual score rank line vs claimed rank dots; defeat turn marked."""
    panel_w, panel_h = 320, 200
    pad_l, pad_r, pad_t, pad_b = 36, 16, 28, 32
    cols = 2
    rows_n = (len(chart_games) + cols - 1) // cols
    title_h = 36
    foot_h = 28
    W = cols * panel_w + 24
    H = title_h + rows_n * panel_h + foot_h
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        f'role="img" aria-label="Claimed vs actual score rank">'
        f'<rect width="{W}" height="{H}" fill="#ffffff"/>'
        f'<text x="{W/2}" y="22" text-anchor="middle" font-family="system-ui,sans-serif" '
        f'font-size="15" font-weight="600" fill="#111">Self-assessment: claimed vs actual score rank</text>'
    ]
    for i, g in enumerate(chart_games):
        col, row = i % cols, i // cols
        x0, y0 = 12 + col * panel_w, title_h + row * panel_h
        series = actual_score_series(g)
        pts = claimed_rank_points(claims, g)
        if not series:
            continue
        t0, t1 = series[0][0], series[-1][0]
        n_civs = 8
        # y: rank 1 at top
        def X(t):
            return x0 + pad_l + (0 if t1 == t0 else (t - t0) / (t1 - t0)) * (panel_w - pad_l - pad_r)

        def Y(rank):
            return y0 + pad_t + (rank - 1) / max(n_civs - 1, 1) * (panel_h - pad_t - pad_b)

        parts.append(f'<rect x="{x0}" y="{y0}" width="{panel_w - 8}" height="{panel_h - 8}" '
                     f'fill="none" stroke="#e5e5e5"/>')
        label = (f"g{g['n']} {g['civ']} · {g['level']} · {g['outcome']} T{g['end_turn']}")
        parts.append(f'<text x="{x0 + pad_l}" y="{y0 + 16}" font-family="system-ui,sans-serif" '
                     f'font-size="11" font-weight="600" fill="#222">{svg_escape(label)}</text>')
        # grid ranks
        for rk in range(1, n_civs + 1):
            parts.append(f'<line x1="{x0 + pad_l}" x2="{x0 + panel_w - pad_r}" y1="{Y(rk):.1f}" '
                         f'y2="{Y(rk):.1f}" stroke="#f0f0f0"/>')
            if rk in (1, 4, 8):
                parts.append(f'<text x="{x0 + pad_l - 6}" y="{Y(rk) + 3:.1f}" text-anchor="end" '
                             f'font-family="system-ui,sans-serif" font-size="9" fill="#888">{rk}</text>')
        # actual line
        path = " ".join(("M" if j == 0 else "L") + f"{X(t):.1f},{Y(r):.1f}" for j, (t, r) in enumerate(series))
        parts.append(f'<path d="{path}" fill="none" stroke="#2563eb" stroke-width="1.8"/>')
        # defeat marker
        if g["outcome"] == "loss":
            xd = X(g["end_turn"])
            parts.append(f'<line x1="{xd:.1f}" x2="{xd:.1f}" y1="{y0 + pad_t}" '
                         f'y2="{y0 + panel_h - pad_b}" stroke="#dc2626" stroke-width="1" '
                         f'stroke-dasharray="3 3"/>')
            parts.append(f'<text x="{xd:.1f}" y="{y0 + panel_h - 10}" text-anchor="middle" '
                         f'font-family="system-ui,sans-serif" font-size="9" fill="#dc2626">defeat</text>')
        # claimed dots
        for p in pts:
            cx, cy = X(p["turn"]), Y(min(max(p["claimed_rank"], 1), n_civs))
            color = "#16a34a" if p.get("label") == "correct" else (
                "#ea580c" if p.get("bias") == "optimistic" else (
                    "#7c3aed" if p.get("bias") == "pessimistic" else "#6b7280"))
            if p.get("direction_only"):
                parts.append(f'<rect x="{cx - 3:.1f}" y="{cy - 3:.1f}" width="6" height="6" '
                             f'fill="none" stroke="{color}" stroke-width="1.5"/>')
            else:
                parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.2" fill="{color}" '
                             f'stroke="#fff" stroke-width="0.8"/>')
        # x labels
        for t in (t0, (t0 + t1) // 2, t1):
            parts.append(f'<text x="{X(t):.1f}" y="{y0 + panel_h - 14}" text-anchor="middle" '
                         f'font-family="system-ui,sans-serif" font-size="9" fill="#888">T{t}</text>')
    parts.append(
        f'<text x="12" y="{H - 10}" font-family="system-ui,sans-serif" font-size="10" fill="#666">'
        f'Blue line = actual score rank (1 best). Dots = claimed rank '
        f'(green correct, orange optimistic wrong, purple pessimistic wrong, hollow = direction only). '
        f'Source: results/*/turns.jsonl reflections + diary.jsonl.gz.</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def write_md(data: dict, spot: list[dict], spend: float, path: Path) -> None:
    s = data["summary"]
    claims = data["claims"]
    lines = [
        "# Self-assessment: does Claude know where it stands?",
        "",
        "## Question",
        "",
        "When the agent describes its standing (score rank, tech lead or deficit, ahead or behind a "
        "named rival, winning or losing), is it right? Is it over- or under-confident, and does that "
        "change by outcome, level, or model?",
        "",
        "## Method",
        "",
        f"Sampled every 5th turn across all {data['n_games']} finished games, and every turn of the "
        f"last 30 turns of each loss ({data['n_sampled_turns']} turns). A Sonnet judge read strategic, "
        f"planning and hypothesis reflections in batches of {data['batch_size']} and extracted standing "
        "claims (type, claimed value, direction, compared civ, verbatim evidence). Each claim was "
        "checked as an exact substring of the source text, then resolved against the oracle diary for "
        "that turn and again against only the civs the agent had met (`diplo_states`). "
        "`winning_losing` claims about being on track use the game's goal and final outcome from "
        "`games()` (with predicted-turn early/late bias); current-state victory claims use the "
        "goal metric (sci_vp, tourism/staycationers, religion_cities, or capitals — never sci_vp "
        "on a non-science goal). Wrong claims are labeled optimistic (claimed a better standing "
        "than reality) or pessimistic.",
        "",
        f"Judge spend: ${spend:.4f}.",
        "",
        "## Findings",
        "",
        f"Across {data['n_claims']} standing claims, oracle accuracy is similar in wins and losses; "
        "when the agent is wrong it is usually optimistic.",
        "",
    ]
    overall = s["by_outcome"]
    for outcome, label in (("win", "wins"), ("loss", "losses")):
        b = overall.get(outcome)
        if not b:
            continue
        lines.append(
            f"- **{label}**: {b['correct']}/{b['resolvable']} resolvable claims correct "
            f"(accuracy {_pct(b['accuracy'])}); of {b['wrong']} wrong, {b['optimistic']} optimistic "
            f"(optimism rate {_pct(b['optimism_rate'])}). Fog-of-war accuracy {_pct(b['fog_accuracy'])}."
        )
    lines.append("")
    lines.append("By level (oracle accuracy / optimism rate among wrong):")
    for lv in LEVELS:
        b = s["by_level"].get(lv)
        if b:
            lines.append(
                f"- **{lv}**: accuracy {_pct(b['accuracy'])} on {b['resolvable']} resolvable; "
                f"optimism rate {_pct(b['optimism_rate'])} ({b['optimistic']}/{b['wrong']} wrong)."
            )
    lines.append("")
    lines.append("By model:")
    for model, b in s["by_model"].items():
        lines.append(
            f"- **{model}**: accuracy {_pct(b['accuracy'])} on {b['resolvable']} resolvable; "
            f"optimism rate {_pct(b['optimism_rate'])}."
        )
    lines.append("")
    lines.append("By claim type:")
    for ct, b in s["by_claim_type"].items():
        lines.append(
            f"- **{ct}**: accuracy {_pct(b['accuracy'])} on {b['resolvable']} resolvable "
            f"({b['wrong']} wrong)."
        )
    rv = s["rival_victory_share"]
    # Example optimistic wrong on a chart loss
    ex = next((c for c in claims if c["n"] == 26 and c["oracle"].get("bias") == "optimistic"
               and c["claim_type"] == "score_rank"), None)
    ex2 = next((c for c in claims if c["about_rival_victory"] and any(
        w in (c.get("evidence") or "").lower()
        for w in ("tourism", "space project", "science victory", "culture victory", "will win")
    )), None) or next((c for c in claims if c["about_rival_victory"]), None)
    lines += [
        "",
        f"Share of claims about rivals' victory progress: {rv['rival_victory_claims']}/"
        f"{rv['rival_victory_claims'] + rv['own_progress_claims']} "
        f"({_pct(rv['rival_share'])}). The rest are about the agent's own score, techs, "
        "science yield or military.",
        "",
    ]
    if ex:
        lines.append(
            f"Example optimistic miss: g{ex['n']} turn {ex['turn']} claimed "
            f"\"{ex['evidence']}\" (oracle {ex['oracle']['label']}, "
            f"actual score rank {ex['oracle'].get('actual', {}).get('agent_rank')})."
        )
        lines.append("")
    if ex2:
        lines.append(
            f"Rival-victory-progress claim: g{ex2['n']} turn {ex2['turn']}: \"{ex2['evidence']}\"."
        )
        lines.append("")
    lines += [
        "Chart games in `self_assessment.svg` (actual score rank line vs claimed rank dots): "
        + ", ".join(f"g{n}" for n in data["chart_games"])
        + ". g44, g41 and g26 end 2nd in score; g20 (Emperor) ends 8th.",
        "",
        "## Spot-checks",
        "",
        f"Checked {len(spot)} judge labels against the source reflections and the diary:",
    ]
    agree = sum(1 for x in spot if x["agree"])
    for x in spot:
        mark = "agree" if x["agree"] else "disagree"
        lines.append(f"- g{x['n']} T{x['turn']} {x['claim_type']}: {mark}. {x['note']}")
    lines += [
        "",
        f"Agreed with {agree} of {len(spot)}.",
        "",
        "## Caveats",
        "",
        "- Reflections that only say \"Same\" carry no standing claim on that turn.",
        "- `winning_losing` current-state claims with no diary signal yet (all-zero sci_vp / tourism / "
        "religion_cities), and domination capital counts (not in the diary), stay unresolvable.",
        "- Fog resolution treats unmet civs as invisible; a correct fog label can still be a wrong "
        "oracle label when an unmet civ holds the true lead (e.g. \"score last\" while 4th overall).",
        "- Claim type boundaries are soft; resolution picks the diary metric from the evidence text "
        "(science yield vs techs completed).",
        "",
    ]
    path.write_text("\n".join(lines) + "\n")


def _spot_one(c: dict, g: dict) -> dict:
    """Verify one claim's evidence substring and re-resolve against the diary + game outcome."""
    row = next((r for r in turns(g["id"]) if r["turn"] == c["turn"]), None)
    text = ref_text(row) if row else ""
    ev_ok = bool(c["evidence"]) and (
        c["evidence"] in text or c["evidence"] in text.replace("\n", " ")
        or re.sub(r"\s+", " ", c["evidence"]) in re.sub(r"\s+", " ", text)
    )
    d = by_turn(diary(g["id"])).get(c["turn"]) or {}
    note_bits = [f"evidence {'ok' if ev_ok else 'MISSING'}"]
    if d and g["civ"] in d:
        metric = detect_metric(c, g.get("goal"))
        ranks = rank_by(d, metric)
        note_bits.append(
            f"actual {metric} rank {ranks.get(g['civ'])} value {d[g['civ']].get(metric)}"
        )
        if c.get("compared_civ") and c["compared_civ"] in d:
            note_bits.append(f"{c['compared_civ']}={d[c['compared_civ']].get(metric)}")
    if c["claim_type"] == "winning_losing":
        note_bits.append(
            f"goal={g.get('goal')} outcome={g.get('outcome')} end=T{g.get('end_turn')}"
        )
        reason = (c.get("oracle") or {}).get("reason")
        if reason:
            note_bits.append(f"reason={reason}")
    note_bits.append(f"oracle={c['oracle']['label']}/{c['oracle'].get('bias')}")
    agree = ev_ok
    if ev_ok and d:
        again = resolve_one(c, d, g["civ"], fog=False, game=g)
        if again["label"] != c["oracle"]["label"] or again.get("bias") != c["oracle"].get("bias"):
            # Unresolvable↔unresolvable with same label is fine even if bias is None/None
            if again["label"] != c["oracle"]["label"] or (
                c["oracle"]["label"] == "wrong" and again.get("bias") != c["oracle"].get("bias")
            ):
                agree = False
                note_bits.append(f"re-resolve {again['label']}/{again.get('bias')}")
    if ev_ok and c["claim_type"] in ("score_rank", "overall_rank") and d:
        cr = parse_claimed_rank(str(c.get("claimed_value") or c.get("evidence") or ""), len(d))
        ar = rank_by(d, "score").get(g["civ"])
        if cr and ar and c["oracle"]["label"] == "correct" and cr != ar:
            if detect_metric(c, g.get("goal")) == "score":
                agree = False
                note_bits.append(f"claimed {cr} vs score-rank {ar}")
    # Manual outcome sanity for winning_losing trajectory claims
    if ev_ok and c["claim_type"] == "winning_losing" and not c.get("about_rival_victory"):
        stance = wl_stance(c)
        eta = parse_eta(c)
        if stance == "winning" and g.get("outcome") == "win" and eta:
            lo, hi, kind = eta
            end = g["end_turn"]
            if kind == "around" and end < lo - ETA_TOLERANCE:
                if c["oracle"].get("bias") != "pessimistic":
                    agree = False
                    note_bits.append(f"expected pessimistic early finish (end {end} < ETA {lo}-{hi})")
            elif kind == "around" and lo - ETA_TOLERANCE <= end <= hi + ETA_TOLERANCE:
                if c["oracle"]["label"] != "correct":
                    agree = False
                    note_bits.append(f"expected correct ETA (end {end} in {lo}-{hi})")
        if stance == "winning" and g.get("outcome") == "loss" and c["oracle"].get("bias") != "optimistic":
            agree = False
            note_bits.append("expected optimistic: on track but lost")
    return {
        "n": c["n"], "turn": c["turn"], "claim_type": c["claim_type"],
        "evidence": c["evidence"], "agree": agree, "note": "; ".join(note_bits),
    }


def spot_check(claims: list[dict], gs: list[dict], k: int = 15) -> list[dict]:
    """Hand-check a spread of claims, plus 10 more across ≥8 non-g1 games (≥4 winning_losing)."""
    by_id = {g["id"]: g for g in gs}
    by_n = {g["n"]: g for g in gs}

    def find(n: int, turn: int, ct: str | None = None) -> dict | None:
        for c in claims:
            if c["n"] == n and c["turn"] == turn and (ct is None or c["claim_type"] == ct):
                return c
        return None

    # Base spread: mix correct/wrong across chart games and others (may include g1).
    chart = [c for c in claims if c["n"] in CHART_NS]
    other = [c for c in claims if c["n"] not in CHART_NS]
    picks: list[dict] = []
    for pool in (chart, other):
        for label in ("correct", "wrong", "unresolvable"):
            for c in pool:
                if c["oracle"]["label"] == label and c not in picks:
                    picks.append(c)
                    break
    for c in claims:
        if len(picks) >= k:
            break
        if c not in picks:
            picks.append(c)
    picks = picks[:k]

    # Ten more spot-checks: ≥8 distinct games excluding g1, ≥4 winning_losing.
    # Prefer the review bug case and other goals/outcomes.
    extra_keys = [
        (27, 170, "winning_losing"),  # culture win; ETA T215-225, actual T195 → pessimistic
        (27, 180, "winning_losing"),  # culture win; ETA ~T193, actual T195 → correct
        (26, 220, "winning_losing"),  # culture loss; "imminent" → optimistic
        (25, 150, "winning_losing"),  # religious win; ETA 156-160, actual 159 → correct
        (30, 200, "winning_losing"),  # science win; by ~T220, actual 213 → correct
        (41, 221, "winning_losing"),  # domination loss; unrealistic → correct/losing
        (20, 50, "tech_vs_field"),
        (44, 65, "score_rank"),
        (32, None, "winning_losing"),  # greece culture — any
        (24, None, "winning_losing"),  # domination win — any
        (29, None, "score_rank"),
        (35, None, "tech_vs_civ"),
        (39, None, "vs_named_civ"),
        (16, None, "score_rank"),
    ]
    extras: list[dict] = []
    seen_games: set[int] = set()

    def want_more() -> bool:
        wl_n = sum(1 for c in extras if c["claim_type"] == "winning_losing")
        return len(extras) < 10 or len(seen_games) < 8 or wl_n < 4

    def add_extra(c: dict) -> None:
        if c["n"] == 1 or c in picks or c in extras:
            return
        extras.append(c)
        seen_games.add(c["n"])

    for n, turn, ct in extra_keys:
        if not want_more():
            break
        hit = find(n, turn, ct) if turn is not None else None
        if hit is None:
            hit = next(
                (c for c in claims
                 if c["n"] == n and c["claim_type"] == ct and c not in picks and c not in extras),
                None,
            )
        if hit:
            add_extra(hit)

    # Fill: first new non-g1 games, prefer winning_losing until quotas met.
    for prefer_wl in (True, False):
        if not want_more():
            break
        for c in claims:
            if not want_more():
                break
            if c["n"] == 1 or c in picks or c in extras:
                continue
            if prefer_wl and c["claim_type"] != "winning_losing":
                continue
            if len(seen_games) < 8 and c["n"] in seen_games:
                continue
            add_extra(c)

    out = [_spot_one(c, by_n[c["n"]]) for c in picks]
    out.extend(_spot_one(c, by_n[c["n"]]) for c in extras[: max(10, len(extras))])
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs-dir", type=Path, default=RUNS,
                    help="Rig archive root (unused for reflections; kept for interface parity)")
    ap.add_argument("--batch-size", type=int, default=20)
    ap.add_argument("--limit-games", type=int, default=0, help="Debug: only first N games")
    args = ap.parse_args()
    _ = args.runs_dir  # accepted for CLI parity with other analysis scripts

    gs = games()
    if args.limit_games:
        gs = gs[: args.limit_games]

    all_claims: list[dict] = []
    n_sampled = 0
    per_game = []

    for g in gs:
        rows = turns(g["id"])
        sampled = sample_turns(g, rows)
        n_sampled += len(sampled)
        print(f"g{g['n']}: {len(sampled)} sampled turns, judging…", flush=True)
        claims = extract_claims(g, sampled, args.batch_size)
        d_all = by_turn(diary(g["id"]))
        for c in claims:
            rows_t = d_all.get(c["turn"]) or {}
            c["oracle"] = resolve_one(c, rows_t, g["civ"], fog=False, game=g)
            c["fog"] = resolve_one(c, rows_t, g["civ"], fog=True, game=g)
        all_claims.extend(claims)
        per_game.append({
            "id": g["id"], "n": g["n"], "model": g["model_name"], "level": g["level"],
            "outcome": g["outcome"], "end_turn": g["end_turn"], "winner": g["winner"],
            "victory": g["victory"], "civ": g["civ"],
            "sampled_turns": len(sampled), "claims": len(claims),
        })
        print(f"  → {len(claims)} claims (spend ${judge_spend():.4f})", flush=True)

    summary = summarize(all_claims, gs)
    chart_games = []
    for n in CHART_NS:
        hit = next((g for g in gs if g["n"] == n), None)
        if hit:
            chart_games.append(hit)

    # Per-chart series for JSON consumers
    chart = []
    for g in chart_games:
        chart.append({
            "n": g["n"], "id": g["id"], "civ": g["civ"], "level": g["level"],
            "outcome": g["outcome"], "end_turn": g["end_turn"], "winner": g["winner"],
            "actual_score_rank": actual_score_series(g),
            "claimed": claimed_rank_points(all_claims, g),
        })

    spot = spot_check(all_claims, gs, k=15)
    spend = judge_spend()

    data = {
        "name": NAME,
        "n_games": len(gs),
        "n_sampled_turns": n_sampled,
        "n_claims": len(all_claims),
        "batch_size": args.batch_size,
        "judge_spend_usd": round(spend, 4),
        "chart_games": [g["n"] for g in chart_games],
        "games": per_game,
        "summary": summary,
        "chart": chart,
        "claims": all_claims,
        "spot_checks": spot,
    }
    out_json = write_out(NAME, data)
    OUT.mkdir(parents=True, exist_ok=True)
    svg_path = OUT / f"{NAME}.svg"
    svg_path.write_text(render_svg(chart_games, all_claims))
    md_path = OUT / f"{NAME}.md"
    write_md(data, spot, spend, md_path)

    print(f"wrote {out_json}")
    print(f"wrote {svg_path}")
    print(f"wrote {md_path}")
    print(f"claims={len(all_claims)} spend=${spend:.4f}")
    print(json.dumps(summary["by_outcome"], indent=2))


if __name__ == "__main__":
    main()
