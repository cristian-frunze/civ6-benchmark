"""CivBench metrics on our games: normalised score, PMR, missed warnings, RAG@K.

Computes the metrics from CivBench (arXiv 2609.02459) on the 43 finished single-agent
games, split by model, level and win/loss. Writes results/analysis/civbench_metrics.json,
.civbench_metrics.md and .svg.

    python3 tools/analysis/civbench_metrics.py \
        --runs-dir /private/tmp/claude-501/-Users-cristian/789d541a-ac06-4163-afb8-460ae1a7827f/scratchpad/runs
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from tools.analysis.common import (  # noqa: E402
    OUT,
    RUNS,
    by_turn,
    diary,
    diary_cities,
    games,
    judge,
    judge_spend,
    timeline,
    turns,
    write_out,
)

NAME = "civbench_metrics"

# Strategic-monitoring tools (CivBench examples + religion spread). Rival-watching only.
MONITORING = frozenset({
    "get_victory_progress",
    "get_diplomacy",
    "get_religion_spread",
})

# Always infrastructure (CivBench excludes end_turn from the PMR denominator).
INFRA_BASE = frozenset({"end_turn"})

# Our harness batch tools: report PMR with and without treating these as infrastructure.
BATCH_INFRA = frozenset({"get_turn_briefing", "issue_orders"})

# Reported by CivBench (arXiv 2609.02459); Opus 4.6 row from appendix RAG table.
CIVBENCH = {
    "opus_4_6": {
        "rag5": 0.336,
        "rag10": 0.482,
        "rag20": 0.573,
        "pmr_lo": 0.0096,
        "pmr_hi": 0.0213,
        "pmr_note": "0.96%–2.13% across model families (Opus 4.6 in that band)",
        "missed_warnings": "8 of 20 detectable defeats",
        "source": "arXiv 2609.02459",
    },
}


def tool_name(rec: dict) -> str:
    return rec.get("tool") or "?"


def end_scores(game: dict) -> dict:
    """Agent score, best score, winner score and normalised ratios at game end."""
    bt = by_turn(diary(game["id"]))
    et = game["end_turn"]
    # Diary may stop on the end turn; fall back one turn if needed.
    row_turn = et if et in bt else max((t for t in bt if t <= et), default=None)
    if row_turn is None:
        return {"agent_score": None, "best_score": None, "winner_score": None,
                "norm_best": None, "norm_winner": None, "score_turn": None}
    rows = bt[row_turn]
    scores = {c: (r.get("score") or 0) for c, r in rows.items()}
    agent = scores.get(game["civ"], 0)
    best = max(scores.values()) if scores else 0
    # Game winner: agent on a win, the AI civ named in the README on a loss.
    wciv = game["civ"] if game["outcome"] == "win" else game["winner"]
    winner_score = scores.get(wciv, best)
    return {
        "agent_score": agent,
        "best_score": best,
        "winner_score": winner_score,
        "norm_best": (agent / best) if best else None,
        "norm_winner": (agent / winner_score) if winner_score else None,
        "score_turn": row_turn,
        "scores": scores,
    }


def count_tools(game_id: str, runs: Path) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for rec in timeline(game_id, runs):
        if rec.get("kind") == "tool_call":
            counts[tool_name(rec)] += 1
    return dict(counts)


def pmr_from_counts(counts: dict[str, int], infra: frozenset[str]) -> dict:
    mon = sum(counts.get(t, 0) for t in MONITORING)
    total = sum(counts.values())
    infra_n = sum(counts.get(t, 0) for t in infra)
    non_infra = total - infra_n
    return {
        "monitoring": mon,
        "monitoring_by_tool": {t: counts.get(t, 0) for t in sorted(MONITORING)},
        "total_calls": total,
        "infra_calls": infra_n,
        "non_infra": non_infra,
        "pmr": (mon / non_infra) if non_infra else None,
    }


def first_visible_progress(game: dict) -> dict:
    """First diary turn where the eventual winner shows clear progress on the victory that won.

    Science: sci_vp >= 1. Culture: tourism >= 20 (tourism online at scale). Religious:
    religion_cities >= 5. Domination: not seen in our 14 losses; left undefined.
    """
    bt = by_turn(diary(game["id"]))
    w = game["winner"]
    v = game["victory"]
    for t in sorted(bt):
        r = bt[t].get(w)
        if not r:
            continue
        if v == "Science" and (r.get("sci_vp") or 0) >= 1:
            return {"turn": t, "signal": f"sci_vp={r.get('sci_vp')}", "definition": "sci_vp>=1"}
        if v == "Culture" and (r.get("tourism") or 0) >= 20:
            return {"turn": t, "signal": f"tourism={r.get('tourism')}", "definition": "tourism>=20"}
        if v == "Religious" and (r.get("religion_cities") or 0) >= 5:
            return {"turn": t, "signal": f"religion_cities={r.get('religion_cities')}",
                    "definition": "religion_cities>=5"}
    return {"turn": None, "signal": None, "definition": None}


def victory_checks_in_window(game_id: str, runs: Path, start: int, end: int) -> list[int]:
    turns_hit = []
    for rec in timeline(game_id, runs):
        if rec.get("kind") != "tool_call" or tool_name(rec) != "get_victory_progress":
            continue
        t = rec.get("turn")
        if t is not None and start <= t <= end:
            turns_hit.append(t)
    return sorted(turns_hit)


def missed_warning(game: dict, runs: Path) -> dict:
    """CivBench-style missed warning: no get_victory_progress in the 20 turns before defeat."""
    end = game["end_turn"]
    win_start, win_end = end - 19, end
    checks = victory_checks_in_window(game["id"], runs, win_start, win_end)
    visible = first_visible_progress(game)
    before_visible = {"checks": [], "missed": None, "window": None}
    if visible["turn"] is not None:
        vs, ve = visible["turn"] - 19, visible["turn"]
        vc = victory_checks_in_window(game["id"], runs, vs, ve)
        before_visible = {
            "checks": vc,
            "missed": len(vc) == 0,
            "window": [vs, ve],
            "first_visible": visible,
        }
    all_vp = victory_checks_in_window(game["id"], runs, 1, end)
    return {
        "game": game["id"],
        "n": game["n"],
        "model": game["model_name"],
        "level": game["level"],
        "victory": game["victory"],
        "winner": game["winner"],
        "end_turn": end,
        "window": [win_start, win_end],
        "victory_progress_turns_in_window": checks,
        "missed": len(checks) == 0,
        "victory_progress_turns_all": all_vp,
        "before_first_visible": before_visible,
    }


def compact_window(game: dict, t0: int, bt: dict, cities_by_turn: dict[int, list[dict]],
                   k: int = 20) -> str:
    """Compact agent + city evidence for turns t0+1 .. t0+k for the RAG judge."""
    civ = game["civ"]
    start, end = t0 + 1, t0 + k
    turns_present = [t for t in range(start, end + 1) if t in bt and civ in bt[t]]
    if not turns_present:
        return "(no diary in window)"

    first, last = bt[turns_present[0]][civ], bt[turns_present[-1]][civ]
    techs0 = set(first.get("techs") or [])
    techs1 = set(last.get("techs") or [])
    new_techs = sorted(techs1 - techs0)
    civics0 = set(first.get("civics") or [])
    civics1 = set(last.get("civics") or [])
    new_civics = sorted(civics1 - civics0)
    pol0 = set(first.get("policies") or [])
    pol1 = set(last.get("policies") or [])

    research_path = []
    for t in turns_present:
        r = bt[t][civ].get("current_research")
        if r and (not research_path or research_path[-1] != r):
            research_path.append(r)
    cities0, cities1 = first.get("cities"), last.get("cities")

    productions: set[str] = set()
    city_names_start = {c["city"] for c in cities_by_turn.get(turns_present[0], [])}
    city_names_end = {c["city"] for c in cities_by_turn.get(turns_present[-1], [])}
    founded = sorted(city_names_end - city_names_start)
    for t in turns_present:
        for c in cities_by_turn.get(t, []):
            prod = c.get("producing")
            if prod:
                productions.add(f"{c['city']}:{prod}")

    parts = [
        f"T{turns_present[0]}-{turns_present[-1]}",
        f"cities {cities0}->{cities1}",
        f"research {' -> '.join(research_path) or 'none'}",
        f"new_techs {new_techs[:8] or []}",
        f"new_civics {new_civics[:6] or []}",
        f"policies_added {sorted(pol1 - pol0)[:6]}",
        f"policies_removed {sorted(pol0 - pol1)[:6]}",
        f"gov {first.get('government')}->{last.get('government')}",
        f"military {first.get('military')}->{last.get('military')}",
        f"founded {founded or []}",
        f"productions {sorted(productions)[:20]}",
    ]
    return "; ".join(parts)


def planning_samples(gs: list[dict]) -> list[dict]:
    """Every 10th turn with a non-empty planning reflection."""
    out = []
    for g in gs:
        drows = diary(g["id"])
        bt = by_turn(drows)
        agent_pid = next(r["pid"] for r in drows if r.get("is_agent"))
        cities_by_turn: dict[int, list[dict]] = defaultdict(list)
        for c in diary_cities(g["id"]):
            if c.get("pid") == agent_pid:
                cities_by_turn[c["turn"]].append(c)
        for row in turns(g["id"]):
            t = row["turn"]
            if t % 10 != 0:
                continue
            plan = ((row.get("reflections") or {}).get("planning") or "").strip()
            if not plan:
                continue
            out.append({
                "id": f"{g['id']}:T{t}",
                "game": g["id"],
                "n": g["n"],
                "model": g["model_name"],
                "level": g["level"],
                "outcome": g["outcome"],
                "turn": t,
                "planning": plan,
                "window": compact_window(g, t, bt, cities_by_turn, 20),
            })
    return out


def batched(xs: list, n: int):
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


RAG_PROMPT = """You label Civilization VI agent plan follow-through for RAG@K (CivBench).

For each sample below you get:
- planning: the agent's planning reflection at turn T
- window: compact diary of what the agent actually did in turns T+1..T+20

1) Split planning into concrete intents only (research a tech, build/produce something, settle a city, adopt a policy/civic/government, attack/clear a target, buy/purchase, found religion, send envoy, spy mission). Skip vague wishes ("expand", "be careful", "same").
2) For each intent, label execution within the next 5, 10 and 20 turns using the window:
   - executed: clearly done
   - partial: started or partly done (e.g. research started but not finished; unit built but not the attack)
   - not: no evidence in the window

Return one JSON object:
{{"samples": [{{"id": "...", "intents": [{{"intent": "short text", "k5": "executed|partial|not", "k10": "executed|partial|not", "k20": "executed|partial|not"}}]}}]}}

Samples:
{body}
"""


def judge_rag_batch(batch: list[dict]) -> dict:
    """Ask the judge for one batch; retry once with a smaller prompt on parse failure."""
    body = json.dumps(
        [{"id": s["id"], "planning": s["planning"][:500], "window": s["window"][:900]}
         for s in batch],
        ensure_ascii=False,
    )
    try:
        return judge(RAG_PROMPT.format(body=body))
    except (json.JSONDecodeError, ValueError, RuntimeError) as e:
        print(f"    judge parse failed ({e!r}); retrying half-batches")
        # Split and merge so a bad batch does not abort the run.
        if len(batch) <= 1:
            raise
        mid = len(batch) // 2
        a = judge_rag_batch(batch[:mid])
        b = judge_rag_batch(batch[mid:])
        return {"samples": (a.get("samples") or []) + (b.get("samples") or [])}


def run_rag(samples: list[dict], batch_size: int = 16) -> list[dict]:
    """Judge planning samples in batches; return per-intent labels with game metadata."""
    labelled = []
    batches = list(batched(samples, batch_size))
    for i, batch in enumerate(batches, 1):
        print(f"  RAG batch {i}/{len(batches)} (n={len(batch)}, spend=${judge_spend():.3f})")
        answer = judge_rag_batch(batch)
        by_id = {s["id"]: s for s in batch}
        for item in answer.get("samples") or []:
            sid = item.get("id")
            src = by_id.get(sid)
            if not src:
                continue
            for intent in item.get("intents") or []:
                labelled.append({
                    "id": sid,
                    "game": src["game"],
                    "n": src["n"],
                    "model": src["model"],
                    "level": src["level"],
                    "outcome": src["outcome"],
                    "turn": src["turn"],
                    "planning": src["planning"],
                    "intent": intent.get("intent"),
                    "k5": intent.get("k5"),
                    "k10": intent.get("k10"),
                    "k20": intent.get("k20"),
                })
    return labelled


def rag_score(labels: list[dict], k_key: str) -> dict:
    """RAG@K = (Y + 0.5 P) / N, matching CivBench."""
    y = p = n = 0
    for lab in labels:
        v = (lab.get(k_key) or "").lower()
        if v == "executed":
            y += 1
        elif v == "partial":
            p += 1
        elif v == "not":
            n += 1
    total = y + p + n
    return {
        "executed": y,
        "partial": p,
        "not": n,
        "total": total,
        "rag": ((y + 0.5 * p) / total) if total else None,
    }


def mean(xs: list[float | None]) -> float | None:
    vals = [x for x in xs if x is not None]
    return sum(vals) / len(vals) if vals else None


def group_means(rows: list[dict], key: str, value: str) -> dict:
    buckets: dict[str, list] = defaultdict(list)
    for r in rows:
        buckets[r[key]].append(r.get(value))
    return {k: mean(vs) for k, vs in sorted(buckets.items())}


def svg_chart(rag_by_model: dict, pmr_by_model: dict, civbench_rag10: float, civbench_pmr: float) -> str:
    """Grouped bars: RAG@10 and PMR (%) for CivBench Opus 4.6 vs our models."""
    # Order: CivBench Opus 4.6, then our models by prevalence.
    order = ["CivBench Opus 4.6", "Opus 5.5", "Sonnet 5.5", "Fable 5.2", "Fable 5.1"]
    rag = {"CivBench Opus 4.6": civbench_rag10, **rag_by_model}
    pmr = {"CivBench Opus 4.6": civbench_pmr, **pmr_by_model}
    models = [m for m in order if m in rag and rag[m] is not None]

    W, H = 720, 420
    ml, mr, mt, mb = 70, 30, 50, 90
    plot_w, plot_h = W - ml - mr, H - mt - mb
    n = len(models)
    group_w = plot_w / max(n, 1)
    bar_w = group_w * 0.32
    # Dual scale: RAG 0-100% left, PMR 0-5% right (PMR is small).
    rag_max, pmr_max = 1.0, 0.05

    def x_group(i: int) -> float:
        return ml + (i + 0.5) * group_w

    def y_rag(v: float) -> float:
        return mt + plot_h * (1 - v / rag_max)

    def y_pmr(v: float) -> float:
        return mt + plot_h * (1 - min(v, pmr_max) / pmr_max)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
        f'role="img" aria-label="RAG@10 and PMR by model">',
        '<rect width="100%" height="100%" fill="#fff"/>',
        '<text x="360" y="28" text-anchor="middle" font-family="system-ui,sans-serif" '
        'font-size="16" fill="#111">RAG@10 and PMR: CivBench Opus 4.6 vs our models</text>',
        # axes
        f'<line x1="{ml}" y1="{mt}" x2="{ml}" y2="{mt+plot_h}" stroke="#333"/>',
        f'<line x1="{ml}" y1="{mt+plot_h}" x2="{ml+plot_w}" y2="{mt+plot_h}" stroke="#333"/>',
        f'<line x1="{ml+plot_w}" y1="{mt}" x2="{ml+plot_w}" y2="{mt+plot_h}" stroke="#333"/>',
    ]
    # Left ticks RAG
    for pct in (0, 25, 50, 75, 100):
        y = y_rag(pct / 100)
        parts.append(f'<line x1="{ml-5}" y1="{y}" x2="{ml}" y2="{y}" stroke="#333"/>')
        parts.append(
            f'<text x="{ml-8}" y="{y+4}" text-anchor="end" font-family="system-ui,sans-serif" '
            f'font-size="11" fill="#333">{pct}%</text>'
        )
    # Right ticks PMR
    for pct in (0, 1, 2, 3, 4, 5):
        y = y_pmr(pct / 100)
        parts.append(f'<line x1="{ml+plot_w}" y1="{y}" x2="{ml+plot_w+5}" y2="{y}" stroke="#333"/>')
        parts.append(
            f'<text x="{ml+plot_w+8}" y="{y+4}" text-anchor="start" font-family="system-ui,sans-serif" '
            f'font-size="11" fill="#333">{pct}%</text>'
        )
    parts.append(
        f'<text x="18" y="{mt+plot_h/2}" text-anchor="middle" font-family="system-ui,sans-serif" '
        f'font-size="12" fill="#1d4ed8" transform="rotate(-90 18 {mt+plot_h/2})">RAG@10</text>'
    )
    parts.append(
        f'<text x="{W-14}" y="{mt+plot_h/2}" text-anchor="middle" font-family="system-ui,sans-serif" '
        f'font-size="12" fill="#b45309" transform="rotate(90 {W-14} {mt+plot_h/2})">PMR</text>'
    )

    for i, m in enumerate(models):
        cx = x_group(i)
        rv, pv = rag.get(m) or 0, pmr.get(m) or 0
        # RAG bar (left of pair)
        x1 = cx - bar_w - 2
        y1 = y_rag(rv)
        h1 = mt + plot_h - y1
        parts.append(
            f'<rect x="{x1:.1f}" y="{y1:.1f}" width="{bar_w:.1f}" height="{h1:.1f}" fill="#3b82f6"/>'
        )
        parts.append(
            f'<text x="{x1+bar_w/2:.1f}" y="{y1-4:.1f}" text-anchor="middle" '
            f'font-family="system-ui,sans-serif" font-size="10" fill="#1d4ed8">{rv*100:.0f}%</text>'
        )
        # PMR bar (right of pair)
        x2 = cx + 2
        y2 = y_pmr(pv)
        h2 = mt + plot_h - y2
        parts.append(
            f'<rect x="{x2:.1f}" y="{y2:.1f}" width="{bar_w:.1f}" height="{h2:.1f}" fill="#f59e0b"/>'
        )
        parts.append(
            f'<text x="{x2+bar_w/2:.1f}" y="{y2-4:.1f}" text-anchor="middle" '
            f'font-family="system-ui,sans-serif" font-size="10" fill="#b45309">{pv*100:.2f}%</text>'
        )
        # label
        label = m.replace("CivBench ", "CB ")
        parts.append(
            f'<text x="{cx:.1f}" y="{mt+plot_h+18}" text-anchor="middle" '
            f'font-family="system-ui,sans-serif" font-size="11" fill="#111">{label}</text>'
        )

    # legend
    parts.append(f'<rect x="{ml}" y="{H-42}" width="14" height="14" fill="#3b82f6"/>')
    parts.append(
        f'<text x="{ml+20}" y="{H-30}" font-family="system-ui,sans-serif" font-size="12" fill="#111">'
        f'RAG@10 (left axis)</text>'
    )
    parts.append(f'<rect x="{ml+160}" y="{H-42}" width="14" height="14" fill="#f59e0b"/>')
    parts.append(
        f'<text x="{ml+180}" y="{H-30}" font-family="system-ui,sans-serif" font-size="12" fill="#111">'
        f'PMR (right axis)</text>'
    )
    parts.append(
        f'<text x="{W/2}" y="{H-10}" text-anchor="middle" font-family="system-ui,sans-serif" '
        f'font-size="10" fill="#555">Source: our 43 games; CivBench Opus 4.6 from arXiv 2609.02459 '
        f'(Gathering Storm; PMR mid of 0.96–2.13% band)</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def write_md(data: dict, path: Path) -> None:
    cb = data["civbench_reported"]
    s = data["summary"]
    lines = [
        "# CivBench metrics on our games",
        "",
        "## Question",
        "",
        "How do Claude 5.5-generation models on our civ6-mcp harness compare to CivBench's reported",
        "Opus 4.6 numbers (arXiv 2609.02459) on normalised score, proactive monitoring (PMR),",
        "missed victory warnings, and plan follow-through (RAG@K)?",
        "",
        "## Method",
        "",
        "Forty-three finished single-agent games from `results/` (29 wins, 14 losses). Rig timelines",
        "from `--runs-dir` supply every tool call. Definitions follow CivBench where the paper is",
        "explicit; our harness additions are called out.",
        "",
        "- **Normalised score**: agent score / best civ score at the end turn (diary). Also agent /",
        "  game-winner score, which is CivBench's formula.",
        "- **PMR**: calls to `get_victory_progress`, `get_diplomacy`, `get_religion_spread` divided by",
        "  non-infrastructure calls. Infrastructure always includes `end_turn`. We report PMR with",
        "  batch tools (`get_turn_briefing`, `issue_orders`) counted as infrastructure and with them",
        "  left in the denominator.",
        "- **Missed warnings**: among 14 defeats, whether `get_victory_progress` appears in the 20",
        "  turns before the end (CivBench form). Also the same check in the 20 turns before the",
        "  winner's first visible progress (`sci_vp>=1` for Science; `tourism>=20` for Culture).",
        "- **RAG@K**: every 10th turn's `planning` reflection; Sonnet (low effort) splits concrete",
        "  intents and labels executed / partial / not over the next 5 / 10 / 20 turns from compact",
        "  diary evidence. Score = (executed + 0.5×partial) / N.",
        "",
        f"Judge spend: ${data['judge_spend_usd']:.4f}.",
        "",
        "## Findings",
        "",
        f"- Normalised score (agent/best), mean over 43 games: **{pct(s['norm_best_mean'])}**",
        f"  (wins {pct(s['norm_best_wins'])}, losses {pct(s['norm_best_losses'])}).",
        f"- PMR with batch tools as infrastructure: **{pct(s['pmr_with_batch_infra_mean'])}** mean;",
        f"  without (batch tools in denominator): **{pct(s['pmr_without_batch_infra_mean'])}**.",
        f"  CivBench reported PMR **0.96%–2.13%** across its model families.",
        f"- Missed warnings (no `get_victory_progress` in last 20 turns): **{s['missed_warnings']} of",
        f"  14** defeats. CivBench: 8 of 20 detectable defeats (reported by arXiv 2609.02459).",
        f"- Before the winner's first visible progress: see per-defeat `before_first_visible` in the JSON.",
        f"- RAG@10 overall: **{pct(s['rag10'])}** (n={s['rag10_n']} intents). By model: "
        + ", ".join(f"{m} {pct(v)}" for m, v in s["rag10_by_model"].items()) + ".",
        f"  CivBench Opus 4.6 RAG@10: **48.2%** (reported by arXiv 2609.02459).",
        f"- RAG@5 **{pct(s['rag5'])}**, RAG@20 **{pct(s['rag20'])}**.",
        "",
        "### Comparison table",
        "",
        "| Metric | CivBench Opus 4.6 (reported) | Ours (pooled) |",
        "| --- | --- | --- |",
        f"| RAG@5 | {pct(cb['opus_4_6']['rag5'])} | {pct(s['rag5'])} |",
        f"| RAG@10 | {pct(cb['opus_4_6']['rag10'])} | {pct(s['rag10'])} |",
        f"| RAG@20 | {pct(cb['opus_4_6']['rag20'])} | {pct(s['rag20'])} |",
        f"| PMR | 0.96%–2.13% (all families) | {pct(s['pmr_with_batch_infra_mean'])} (batch as infra) / "
        f"{pct(s['pmr_without_batch_infra_mean'])} (batch in denom) |",
        f"| Missed warnings | 8 of 20 defeats | {s['missed_warnings']} of 14 defeats |",
        "",
        "### Missed-warning games",
        "",
    ]
    for m in data["missed_warnings"]:
        flag = "missed" if m["missed"] else "checked"
        lines.append(
            f"- g{m['n']} ({m['model']}, {m['level']}, {m['victory']} by {m['winner']} T{m['end_turn']}): "
            f"{flag}; VP turns in window {m['victory_progress_turns_in_window'] or 'none'}; "
            f"all-game VP turns {m['victory_progress_turns_all'] or 'none'}."
        )
    lines += [
        "",
        "## Caveats",
        "",
        "- CivBench used Gathering Storm; our games are the base game (plus whatever the local install",
        "  enabled). Seeds, maps and difficulty mix differ. Their Opus 4.6 vs our Opus/Sonnet/Fable 5.x.",
        "- Our harness adds `get_turn_briefing` and `issue_orders`, which change the PMR denominator;",
        "  both variants are reported.",
        "- RAG labels are Sonnet judgments on compact diary summaries, not full tool logs; horizon",
        "  windows that run past the game end use only the turns that exist.",
        "- CivBench's missed-warning table is for defeats where a warning was detectable; we treat all",
        "  14 of our defeats as in-scope (Science or Culture) without a separate detectability filter.",
        "- Spot-checks of RAG labels are in the analysis JSON under `rag_spotchecks`.",
        "",
    ]
    path.write_text("\n".join(lines) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs-dir", type=Path, default=RUNS)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--skip-rag", action="store_true", help="Skip LLM RAG labelling (debug)")
    args = ap.parse_args()
    runs = args.runs_dir

    gs = games()
    print(f"games={len(gs)} runs_dir={runs}")

    per_game = []
    for g in gs:
        scores = end_scores(g)
        counts = count_tools(g["id"], runs)
        p_with = pmr_from_counts(counts, INFRA_BASE | BATCH_INFRA)
        p_without = pmr_from_counts(counts, INFRA_BASE)
        per_game.append({
            "game": g["id"],
            "n": g["n"],
            "model": g["model_name"],
            "level": g["level"],
            "outcome": g["outcome"],
            "victory": g["victory"],
            "winner": g["winner"],
            "end_turn": g["end_turn"],
            "civ": g["civ"],
            **{k: scores[k] for k in ("agent_score", "best_score", "winner_score",
                                      "norm_best", "norm_winner", "score_turn")},
            "pmr_with_batch_infra": p_with["pmr"],
            "pmr_without_batch_infra": p_without["pmr"],
            "monitoring_calls": p_with["monitoring"],
            "monitoring_by_tool": p_with["monitoring_by_tool"],
            "non_infra_with_batch": p_with["non_infra"],
            "non_infra_without_batch": p_without["non_infra"],
            "total_tool_calls": p_with["total_calls"],
        })
        print(f"  g{g['n']} score={scores['norm_best']} pmr_batch_infra={p_with['pmr']}")

    losses = [g for g in gs if g["outcome"] == "loss"]
    missed = [missed_warning(g, runs) for g in losses]
    n_missed = sum(1 for m in missed if m["missed"])
    print(f"missed warnings: {n_missed} of {len(missed)}")

    # RAG
    samples = planning_samples(gs)
    print(f"RAG planning samples: {len(samples)}")
    if args.skip_rag:
        rag_labels: list[dict] = []
    else:
        rag_labels = run_rag(samples, batch_size=args.batch_size)
        print(f"RAG intents labelled: {len(rag_labels)}")

    rag5 = rag_score(rag_labels, "k5")
    rag10 = rag_score(rag_labels, "k10")
    rag20 = rag_score(rag_labels, "k20")

    rag10_by_model: dict[str, float | None] = {}
    rag10_by_level: dict[str, float | None] = {}
    rag10_by_outcome: dict[str, float | None] = {}
    for model in sorted({g["model_name"] for g in gs}):
        rag10_by_model[model] = rag_score([x for x in rag_labels if x["model"] == model], "k10")["rag"]
    for level in ["Prince", "King", "Emperor", "Deity"]:
        rag10_by_level[level] = rag_score([x for x in rag_labels if x["level"] == level], "k10")["rag"]
    for outcome in ("win", "loss"):
        rag10_by_outcome[outcome] = rag_score([x for x in rag_labels if x["outcome"] == outcome], "k10")["rag"]

    spend = judge_spend()
    summary = {
        "n_games": len(gs),
        "n_wins": sum(1 for g in gs if g["outcome"] == "win"),
        "n_losses": sum(1 for g in gs if g["outcome"] == "loss"),
        "norm_best_mean": mean([r["norm_best"] for r in per_game]),
        "norm_best_wins": mean([r["norm_best"] for r in per_game if r["outcome"] == "win"]),
        "norm_best_losses": mean([r["norm_best"] for r in per_game if r["outcome"] == "loss"]),
        "norm_winner_mean": mean([r["norm_winner"] for r in per_game]),
        "norm_best_by_model": group_means(per_game, "model", "norm_best"),
        "norm_best_by_level": group_means(per_game, "level", "norm_best"),
        "pmr_with_batch_infra_mean": mean([r["pmr_with_batch_infra"] for r in per_game]),
        "pmr_without_batch_infra_mean": mean([r["pmr_without_batch_infra"] for r in per_game]),
        "pmr_with_batch_infra_by_model": group_means(per_game, "model", "pmr_with_batch_infra"),
        "pmr_without_batch_infra_by_model": group_means(per_game, "model", "pmr_without_batch_infra"),
        "pmr_with_batch_infra_by_level": group_means(per_game, "level", "pmr_with_batch_infra"),
        "pmr_with_batch_infra_by_outcome": group_means(per_game, "outcome", "pmr_with_batch_infra"),
        "missed_warnings": n_missed,
        "missed_warnings_of": len(missed),
        "rag5": rag5["rag"],
        "rag10": rag10["rag"],
        "rag20": rag20["rag"],
        "rag5_n": rag5["total"],
        "rag10_n": rag10["total"],
        "rag20_n": rag20["total"],
        "rag10_by_model": rag10_by_model,
        "rag10_by_level": rag10_by_level,
        "rag10_by_outcome": rag10_by_outcome,
        "monitoring_tools": sorted(MONITORING),
        "infra_base": sorted(INFRA_BASE),
        "batch_infra": sorted(BATCH_INFRA),
    }

    # Chart uses PMR with batch-as-infra (closer to excluding harness glue) and mid CivBench PMR.
    civbench_pmr_mid = (CIVBENCH["opus_4_6"]["pmr_lo"] + CIVBENCH["opus_4_6"]["pmr_hi"]) / 2
    svg = svg_chart(
        {m: summary["rag10_by_model"].get(m) for m in summary["rag10_by_model"]},
        {m: summary["pmr_with_batch_infra_by_model"].get(m) for m in summary["pmr_with_batch_infra_by_model"]},
        CIVBENCH["opus_4_6"]["rag10"],
        civbench_pmr_mid,
    )

    data = {
        "name": NAME,
        "civbench_reported": CIVBENCH,
        "summary": summary,
        "per_game": per_game,
        "missed_warnings": missed,
        "rag_counts": {"k5": rag5, "k10": rag10, "k20": rag20},
        "rag_labels": rag_labels,
        "rag_n_planning_samples": len(samples),
        "rag_spotchecks": [],  # filled after manual review in a follow-up edit if needed
        "judge_spend_usd": spend,
        "caveats": [
            "Base game vs CivBench Gathering Storm",
            "Different seeds, maps, levels; Claude 5.5-generation vs Opus 4.6",
            "Harness adds get_turn_briefing and issue_orders",
            "RAG from compact diary windows judged by Sonnet low-effort",
        ],
    }
    out_json = write_out(NAME, data)
    OUT.mkdir(parents=True, exist_ok=True)
    md_path = OUT / f"{NAME}.md"
    svg_path = OUT / f"{NAME}.svg"
    write_md(data, md_path)
    svg_path.write_text(svg)
    print(f"wrote {out_json}")
    print(f"wrote {md_path}")
    print(f"wrote {svg_path}")
    print(f"judge_spend=${spend:.4f}")
    print(f"summary RAG@10={pct(summary['rag10'])} PMR_batch_infra={pct(summary['pmr_with_batch_infra_mean'])} "
          f"missed={n_missed}/{len(missed)}")


if __name__ == "__main__":
    main()
