"""Build a bank of the agent's own words around key moments in losses and dramatic wins.

For each of the 14 losses plus g37, g28 and g36: gather thinking, text and reflections from the
last 15 turns, around the first turn the eventual winner's civ and victory type both appear, and
the final post-game message. A batched Sonnet judge picks 3-5 short verbatim lines per game.
Every quote is checked as an exact substring of its source before it is written out.

    python3 tools/analysis/quotes.py --runs-dir /path/to/runs
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analysis import common  # noqa: E402

REF_FIELDS = ("tactical", "strategic", "tooling", "planning", "hypothesis")
VICTORY_WORDS = {
    "Science": ("science", "scientific", "spaceport", "space race", "exoplanet", "lagrange", "mars"),
    "Culture": ("culture", "cultural", "tourism", "tourist", "great work"),
    "Domination": ("domination", "capital", "conquer", "capture the capital"),
    "Religious": ("religion", "religious", "convert", "apostle", "theological"),
}

# Known strong line that must appear for g44.
G44_LINE = (
    "I hadn't been checking `get_victory_progress`, so India's lead in tourism "
    "went unnoticed until the game ended."
)


def target_games() -> list[dict]:
    games = common.games()
    by_n = {g["n"]: g for g in games}
    out = [g for g in games if g["outcome"] == "loss"]
    for n in (37, 28, 36):
        if n in by_n and by_n[n] not in out:
            out.append(by_n[n])
    out.sort(key=lambda g: g["n"])
    return out


def victory_match(text: str, victory: str) -> bool:
    t = text.lower()
    if victory.lower() in t:
        return True
    return any(w in t for w in VICTORY_WORDS.get(victory, ()))


def collect_records(game: dict, runs: Path) -> list[dict]:
    """Source records with {turn, kind, text} for judging windows."""
    records: list[dict] = []
    tl = common.timeline(game["id"], runs)
    if not tl:
        return records
    end = game["end_turn"]
    # Last 15 agent turns (inclusive) plus anything after the end (closing message).
    last_lo = max(1, end - 14)
    for r in tl:
        kind = r.get("kind")
        if kind not in ("thinking", "text"):
            continue
        turn = r.get("turn")
        text = (r.get("text") or "").strip()
        if not text or not isinstance(turn, int):
            continue
        if turn >= last_lo:
            records.append({"turn": turn, "kind": kind, "text": text})

    # Threat window: first turn where winner name and victory type co-occur.
    winner = game.get("winner") or ""
    victory = game.get("victory") or ""
    threat_turn = None
    for r in tl:
        if r.get("kind") not in ("thinking", "text"):
            continue
        text = r.get("text") or ""
        turn = r.get("turn")
        if not isinstance(turn, int):
            continue
        if winner and winner in text and victory_match(text, victory):
            threat_turn = turn
            break
    if threat_turn is not None:
        lo, hi = max(1, threat_turn - 5), threat_turn + 10
        seen = {(x["turn"], x["kind"], x["text"]) for x in records}
        for r in tl:
            if r.get("kind") not in ("thinking", "text"):
                continue
            turn = r.get("turn")
            text = (r.get("text") or "").strip()
            if not text or not isinstance(turn, int) or not (lo <= turn <= hi):
                continue
            key = (turn, r["kind"], text)
            if key not in seen:
                records.append({"turn": turn, "kind": r["kind"], "text": text})
                seen.add(key)

    # Reflections from turns.jsonl in the same windows.
    turns = common.turns(game["id"])
    turn_set = {r["turn"] for r in records}
    turn_set |= set(range(last_lo, end + 1))
    if threat_turn is not None:
        turn_set |= set(range(max(1, threat_turn - 5), threat_turn + 11))
    for row in turns:
        t = row.get("turn")
        if t not in turn_set:
            continue
        ref = row.get("reflections") or {}
        for field in REF_FIELDS:
            text = (ref.get(field) or "").strip()
            if not text or text == "-":
                continue
            records.append({"turn": t, "kind": f"reflection.{field}", "text": text})

    records.sort(key=lambda r: (r["turn"], r["kind"]))
    return records


def shorten_for_prompt(records: list[dict], max_chars: int = 14000) -> list[dict]:
    """Keep full short lines; trim very long thinking blobs to the first ~400 chars."""
    out = []
    size = 0
    for r in records:
        text = r["text"]
        if len(text) > 500 and r["kind"] == "thinking":
            text = text[:400].rstrip() + "…"
        item = {"turn": r["turn"], "kind": r["kind"], "text": text}
        add = len(text) + 40
        if size + add > max_chars and out:
            break
        out.append(item)
        size += add
    return out


def judge_batch(batch: list[tuple[dict, list[dict]]]) -> dict[str, list[dict]]:
    """One judge call covering several games. Returns {game_id: [{turn, kind, quote}, ...]}."""
    parts = [
        "You are extracting on-screen quote lines for a video about how Claude loses at Civilization VI.",
        "For each game below, pick 3 to 5 short lines (under 30 words each) that are the most telling:",
        "misjudged threats, admitted mistakes, or confident plans that later failed.",
        "Each quote MUST be an exact contiguous substring of one of the provided source texts",
        "(copy characters exactly, including punctuation). Prefer the agent's own voice.",
        "Return one JSON object:",
        '{"games": [{"id": "<game id>", "quotes": [{"turn": <int>, "kind": "<source kind>", "quote": "<exact>"}]}]}',
        "",
    ]
    for game, recs in batch:
        parts.append(
            f"## {game['id']}  (agent={game['civ']}, outcome={game['outcome']}, "
            f"winner={game.get('winner')}, victory={game.get('victory')}, end_turn={game['end_turn']})"
        )
        for r in shorten_for_prompt(recs):
            # Escape nothing: the model must copy substrings; keep sources plain.
            safe = r["text"].replace("\n", " ").strip()
            parts.append(f"[turn {r['turn']} | {r['kind']}] {safe}")
        parts.append("")
    answer = common.judge("\n".join(parts))
    out: dict[str, list[dict]] = {}
    for g in answer.get("games") or []:
        gid = g.get("id")
        if isinstance(gid, str):
            out[gid] = g.get("quotes") or []
    return out


def find_source(quote: str, records: list[dict]) -> dict | None:
    """Return the first record that contains quote as an exact substring."""
    for r in records:
        if quote and quote in r["text"]:
            return r
    return None


def word_count(s: str) -> int:
    return len(re.findall(r"\S+", s))


def context_line(game: dict, turn: int, quote: str) -> str:
    """One-line what-happened-next from game outcome data."""
    end = game["end_turn"]
    winner = game.get("winner")
    victory = game.get("victory")
    if game["outcome"] == "loss":
        if turn >= end:
            return (
                f"After the defeat screen on turn {end}: {winner} had already won a "
                f"{victory} victory."
            )
        left = end - turn
        return (
            f"{left} turn{'s' if left != 1 else ''} later, on turn {end}, {winner} (AI) won a "
            f"{victory} victory; the agent ({game['civ']}) lost."
        )
    # win
    if turn >= end:
        return f"Closing note after the agent's {victory} victory on turn {end}."
    left = end - turn
    return (
        f"{left} turn{'s' if left != 1 else ''} later the agent ({game['civ']}) won a "
        f"{victory} victory on turn {end}."
    )


def ensure_g44_line(game: dict, records: list[dict], quotes: list[dict]) -> list[dict]:
    if game["n"] != 44:
        return quotes
    if any(G44_LINE in (q.get("quote") or "") for q in quotes):
        return quotes
    src = find_source(G44_LINE, records)
    if not src:
        # Try a slightly shorter anchor if punctuation differs.
        for r in records:
            if "get_victory_progress" in r["text"] and "tourism went unnoticed" in r["text"]:
                # Pull the exact sentence from the source.
                m = re.search(
                    r"I hadn't been checking `get_victory_progress`.{0,80}?game ended\.",
                    r["text"],
                )
                if m:
                    quotes = list(quotes) + [{
                        "turn": r["turn"], "kind": r["kind"], "quote": m.group(0),
                    }]
                    return quotes
        return quotes
    quotes = list(quotes) + [{"turn": src["turn"], "kind": src["kind"], "quote": G44_LINE}]
    return quotes


def run(runs: Path) -> tuple[list[dict], float]:
    games = target_games()
    all_records: dict[str, list[dict]] = {}
    for g in games:
        recs = collect_records(g, runs)
        all_records[g["id"]] = recs
        print(f"collected {g['id']}: {len(recs)} source records", flush=True)

    # Batch ~3 games per judge call to stay under budget.
    picked: dict[str, list[dict]] = {}
    batch: list[tuple[dict, list[dict]]] = []
    for g in games:
        batch.append((g, all_records[g["id"]]))
        if len(batch) >= 3:
            print(f"judging {[x[0]['id'] for x in batch]}…", flush=True)
            picked.update(judge_batch(batch))
            batch = []
    if batch:
        print(f"judging {[x[0]['id'] for x in batch]}…", flush=True)
        picked.update(judge_batch(batch))

    bank: list[dict] = []
    dropped = 0
    for g in games:
        raw = ensure_g44_line(g, all_records[g["id"]], picked.get(g["id"]) or [])
        kept = []
        for q in raw:
            quote = (q.get("quote") or "").strip()
            if not quote or word_count(quote) > 35:
                # Allow a little slack over 30; drop if clearly too long.
                if word_count(quote) > 40:
                    dropped += 1
                    continue
            src = find_source(quote, all_records[g["id"]])
            if not src:
                dropped += 1
                continue
            kept.append({
                "game": g["id"],
                "n": g["n"],
                "turn": src["turn"],
                "source_kind": src["kind"],
                "quote": quote,
                "context": context_line(g, src["turn"], quote),
                "outcome": g["outcome"],
                "winner": g.get("winner"),
                "victory": g.get("victory"),
                "agent_civ": g["civ"],
                "level": g["level"],
            })
        # De-dupe by quote text.
        seen = set()
        for row in kept:
            if row["quote"] in seen:
                continue
            seen.add(row["quote"])
            bank.append(row)
        print(f"kept {len(seen)} quotes for {g['id']}", flush=True)

    spend = common.judge_spend()
    return bank, spend


def pick_best(bank: list[dict], n: int = 10) -> list[dict]:
    """Prefer the known g44 line, closing admissions, failed plans; diversify across games."""
    ends = {g["id"]: g["end_turn"] for g in common.games()}

    def score(row: dict) -> float:
        q = row["quote"].lower()
        bonus = 0.0
        if "get_victory_progress" in q:
            bonus += 100
        if any(w in q for w in ("hadn't", "should have", "mistake", "unnoticed", "too late", "i lost")):
            bonus += 30
        if any(w in q for w in ("expect", "will", "within", "plan", "path", "confident", "should hold")):
            bonus += 12
        if any(w in q for w in ("threat", "lead", "behind", "war", "space", "tourism", "science victory")):
            bonus += 8
        if row["outcome"] == "loss":
            bonus += 5
        end = ends.get(row["game"], row["turn"])
        proximity = 1.0 - min(abs(end - row["turn"]), 40) / 40.0
        bonus += 5 * proximity
        return bonus

    ranked = sorted(bank, key=lambda r: (-score(r), r["n"], r["turn"]))
    out, seen_q, per_game = [], set(), {}
    # First pass: at most 2 per game so the reel is not one loss.
    for row in ranked:
        if row["quote"] in seen_q:
            continue
        if per_game.get(row["game"], 0) >= 2:
            continue
        seen_q.add(row["quote"])
        per_game[row["game"]] = per_game.get(row["game"], 0) + 1
        out.append(row)
        if len(out) >= n:
            return out
    # Fill remaining slots without the per-game cap.
    for row in ranked:
        if row["quote"] in seen_q:
            continue
        seen_q.add(row["quote"])
        out.append(row)
        if len(out) >= n:
            break
    return out


def write_md(bank: list[dict], best: list[dict], spend: float, path: Path) -> None:
    lines = [
        "# Agent quote bank",
        "",
        "## Question",
        "",
        "Which of the agent's own lines, around losses and dramatic wins, best show a misjudged "
        "threat, an admitted mistake, or a confident plan that failed?",
        "",
        "## Method",
        "",
        "For each of the 14 losses and for g37, g28 and g36, the script gathered thinking and text "
        "records from the rig timeline plus end-of-turn reflections from the last 15 turns, a "
        "window around the first turn the eventual winner's civ name and victory type both appear, "
        "and the closing message after the game ended. Sonnet (low effort), via `common.judge`, "
        "picked 3–5 short lines per game in batches of three games. Every quote was checked as an "
        f"exact substring of its source before writing. Judge spend for this run: ${spend:.4f}.",
        "",
        "## Findings",
        "",
        f"The bank has {len(bank)} verified quotes across {len({q['game'] for q in bank})} games.",
        "",
        "### Ten best for the video",
        "",
    ]
    for i, row in enumerate(best, 1):
        lines.append(
            f"{i}. **g{row['n']} turn {row['turn']}** ({row['source_kind']}, {row['outcome']}): "
            f"\"{row['quote']}\" — {row['context']}"
        )
        lines.append("")
    lines += [
        "## Caveats",
        "",
        "Threat windows use a simple co-occurrence of the winner's civ name and victory-type "
        "words in the agent's own text; blindsides where the agent never named the threat (g44 "
        "tourism) only contribute the last turns and the closing message. Judge labels were "
        "spot-checked by reading the source records; see the PR report for the agreement count.",
        "",
    ]
    path.write_text("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs-dir", type=Path, default=common.RUNS)
    args = ap.parse_args()
    runs = args.runs_dir

    bank, spend = run(runs)
    best = pick_best(bank, 10)
    payload = {
        "quotes": bank,
        "best": best,
        "judge_spend_usd": round(spend, 4),
        "n_games": len({q["game"] for q in bank}),
        "n_quotes": len(bank),
    }
    common.OUT.mkdir(parents=True, exist_ok=True)
    common.write_out("quotes", payload)
    write_md(bank, best, spend, common.OUT / "quotes.md")
    print(f"wrote {common.OUT / 'quotes.json'} and quotes.md")
    print(f"judge_spend=${spend:.4f}")
    print(common.judge_spend())


if __name__ == "__main__":
    main()
