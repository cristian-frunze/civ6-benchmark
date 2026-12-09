"""Shared loaders for the analysis scripts in tools/analysis/: the games and their outcomes, the committed per-turn
data in results/<game>/, the rig's archive in ~/.civ6-bench/runs/<game>/archive/, and a cached LLM judge.

Committed data (every civ every turn, the agent's turn rows and reflections) is enough for most questions. The rig
archive adds the agent's timeline (thinking summaries, messages, every tool call and result) and civ6-mcp's logs; a
script that needs it takes --runs-dir and skips games it cannot find there.
"""

import gzip
import hashlib
import json
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RESULTS = REPO / "results"
OUT = RESULTS / "analysis"
RUNS = Path("~/.civ6-bench/runs").expanduser()
CACHE = REPO / "tmp" / "judge-cache"  # tmp/ is git-ignored
SYSTEM = "You label game records from Civilization VI benchmark runs. Answer with one JSON object and nothing else."

LEVELS = ["Prince", "King", "Emperor", "Deity"]
MODEL_NAMES = {"claude-opus-5-5": "Opus 5.5", "claude-sonnet-5-5": "Sonnet 5.5", "claude-haiku-5-5": "Haiku 5.5",
               "claude-fable-5-1": "Fable 5.1", "claude-fable-5-2": "Fable 5.2"}

_RESULT = re.compile(r"\*\*Result: ([^*]*)\*\*")
_WIN = re.compile(r"^(Science|Domination|Culture|Religious) victory on turn (\d+)")
_LOSS = re.compile(r"^Defeat(?: on turn (\d+))?\. (\w+) \(AI\) won an? (Science|Domination|Culture|Religious) victory"
                   r"(?: on turn (\d+))?")
_LEVEL = re.compile(r"\bon (Prince|King|Emperor|Deity)\b")


def games(include_stopped: bool = False) -> list[dict]:
    """Every single-agent game in results/, in game order, with its setup and outcome:

    {id, n, model, model_name, effort, goal, level, civ, outcome: "win"|"loss"|"stopped", victory (the winner's
     victory type), winner (the agent's civ on a win, the AI civ on a loss), end_turn}

    Hotseat games (h1, h2) are left out: their seats are separate agents. Stopped games (23, 45) only with
    include_stopped."""
    out = []
    for d in sorted(RESULTS.glob("g*-*"), key=lambda p: int(p.name[1:].split("-")[0])):
        readme = (d / "README.md").read_text()
        first = diary(d.name, limit=1)[0]
        g = {"id": d.name, "n": int(d.name[1:].split("-")[0]), "model": first.get("agent_model", "claude-opus-5-5"),
             "effort": first.get("effort", "high"), "goal": first.get("goal"), "civ": agent_civ(d.name),
             "level": (_LEVEL.search(readme[:1500]) or [None, "Prince"])[1]}
        g["model_name"] = MODEL_NAMES.get(g["model"], g["model"])
        res = _RESULT.search(readme)[1]
        if m := _WIN.match(res):
            g.update(outcome="win", victory=m[1], winner=g["civ"], end_turn=int(m[2]))
        elif m := _LOSS.match(res):
            g.update(outcome="loss", victory=m[3], winner=m[2], end_turn=int(m[1] or m[4]))
        else:
            g.update(outcome="stopped", victory=None, winner=None, end_turn=max(t["turn"] for t in turns(d.name)))
        if g["outcome"] != "stopped" or include_stopped:
            out.append(g)
    return out


def turns(game: str) -> list[dict]:
    """The agent's turn rows: tokens, $, tool calls, the five reflections and its own diary stats."""
    return [json.loads(l) for l in (RESULTS / game / "turns.jsonl").read_text().splitlines() if l.strip()]


def diary(game: str, limit: int | None = None) -> list[dict]:
    """One row per civ per turn, every civ (an oracle view: civs the agent had not met are in it too)."""
    rows = []
    with gzip.open(RESULTS / game / "diary.jsonl.gz", "rt") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
                if limit and len(rows) >= limit:
                    break
    return rows


def diary_cities(game: str) -> list[dict]:
    with gzip.open(RESULTS / game / "diary_cities.jsonl.gz", "rt") as f:
        return [json.loads(l) for l in f if l.strip()]


def agent_civ(game: str) -> str:
    return next(r["civ"] for r in diary(game, limit=20) if r.get("is_agent"))


def by_turn(rows: list[dict]) -> dict[int, dict[str, dict]]:
    """Diary rows as {turn: {civ: row}}."""
    out: dict[int, dict[str, dict]] = {}
    for r in rows:
        out.setdefault(r["turn"], {})[r["civ"]] = r
    return out


def archive(game: str, runs: Path = RUNS) -> Path | None:
    """The game's rig archive, or None when this machine does not have it."""
    a = Path(runs).expanduser() / game / "archive"
    return a if (a / "timeline.jsonl").exists() else None


def timeline(game: str, runs: Path = RUNS) -> list[dict]:
    """The rig's joined timeline (tools/timeline.py): thinking, text, tool_call, tool_result and usage records, each
    tagged with its turn. Empty when the archive is not here."""
    a = archive(game, runs)
    return [json.loads(l) for l in (a / "timeline.jsonl").read_text().splitlines() if l.strip()] if a else []


def write_out(name: str, data) -> Path:
    """Write results/analysis/<name>.json, the file the charts and the video read."""
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{name}.json"
    p.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    return p


def judge(prompt: str, model: str = "sonnet", effort: str = "low") -> dict:
    """Ask Claude (headless Claude Code, no tools) a question whose answer is one JSON object, and return it.

    Answers are cached by prompt in tmp/judge-cache/, so a rerun costs nothing and gives the same labels. Each cache
    entry keeps the call's API-equivalent cost; judge_spend() adds them up."""
    key = hashlib.sha256(f"{model}\n{effort}\n{prompt}".encode()).hexdigest()
    p = CACHE / f"{key}.json"
    if p.exists():
        return json.loads(p.read_text())["answer"]
    CACHE.mkdir(parents=True, exist_ok=True)
    # No tools, settings, MCP servers or Claude Code system prompt: a call costs a fraction of a cent, not 13 cents.
    r = subprocess.run(["claude", "-p", prompt, "--model", model, "--effort", effort, "--tools", "",
                        "--system-prompt", SYSTEM, "--setting-sources", "", "--strict-mcp-config",
                        "--disable-slash-commands", "--output-format", "json"],
                       capture_output=True, text=True, timeout=600, cwd=CACHE)
    if r.returncode:
        raise RuntimeError(f"judge failed: {r.stderr[-500:]}")
    res = json.loads(r.stdout)
    answer = parse_json(res["result"])
    p.write_text(json.dumps({"model": model, "effort": effort, "usd": res.get("total_cost_usd", 0), "answer": answer}))
    return answer


def judge_spend() -> float:
    return sum(json.loads(p.read_text()).get("usd", 0) for p in CACHE.glob("*.json")) if CACHE.exists() else 0.0


def parse_json(text: str) -> dict:
    """The JSON object in a model's answer, with or without a code fence around it."""
    text = text.strip()
    if m := re.search(r"```(?:json)?\s*(.*?)```", text, re.S):
        text = m[1]
    return json.loads(text[text.index("{"): text.rindex("}") + 1])
