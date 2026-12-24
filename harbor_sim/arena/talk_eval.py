"""Does talking pay? A talking bot against the silent house bot, in the same seat, on the same deals, at the same tables.

    python -m harbor_sim.arena.talk_eval run FOLDER --bot NAME=BOT_FOLDER --tables silent,cooperative,talkers --blocks 50
    python -m harbor_sim.arena.talk_eval report FOLDER

A table is the company of the seat under test: three times one character of bots/partners, `mixed` (one of each kind that
talks), `silent` (the house bot), `talkers` (the talking bot itself) or `among:NAME` (one of the bots under test, with
each of the others as a guest). A block is one deal, played in every seat.
`--sims N` gives every house search N playouts in place of a time, which is quick and exactly repeatable. Without it the
normal clock of the arena counts. The deals follow from a secret in FOLDER, so a bot that is added later plays the same
ones, and a stopped run goes on where it was. Every interval is taken over deals, not over games."""

from __future__ import annotations

import argparse
import hashlib
import math
import secrets
import statistics
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from ..parley import from_json
from .referee import TimeControl
from .tournament import Entrant, Game, _rotations, fmt, load, margin, play_game, run, win_share

BOTS = Path(__file__).resolve().parent / "bots"
SILENT = "silent"
CHARACTERS = ("cooperative", "dishonest", "opportunist", "refuser")
MIXED = ("cooperative", "dishonest", "opportunist", "refuser")
TALKERS, AMONG = "talkers", "among:"
AGAIN = 3        # rounds within which the same thing asked of the same player counts as asked again
TABLES = (SILENT, *CHARACTERS, "mixed", TALKERS)
PATIENT = TimeControl(decision_limit=20.0, bank_seconds=3000.0, talk_limit=5.0)  # with --sims the clock decides nothing


# The games

def lineups(tables: list[str], bots: dict[str, str], players: int, options: dict, brain: str) -> dict[tuple[str, str], list[Entrant]]:
    """(table, focus) to the entrants, the one under test first."""
    silent = str(BOTS / "house")
    partner = {"brain": brain, **(options if brain == "house" else {})}

    def focus(name):
        return Entrant(name, bots.get(name, silent), options, kind="focus")
    found = {}
    for table in tables:
        for bot in bots if table == TALKERS else [None]:
            if table == TALKERS:
                company = [Entrant(f"{bot} (table)", bots[bot], options)] * (players - 1)
            elif table.startswith(AMONG):
                host = table[len(AMONG):]
                company = [Entrant(f"{host} (table)", bots[host], options)] * (players - 1)
            elif table == SILENT:
                company = [Entrant("silent (table)", silent, options)] * (players - 1)
            else:
                kinds = MIXED if table == "mixed" else (table,) * players
                company = [Entrant(kind, str(BOTS / "partners"), {"character": kind, **partner}) for kind in kinds[:players - 1]]
            name = f"{table}:{bot}" if bot else table
            for who in (SILENT, *([bot] if bot else bots)):
                found[name, who] = [focus(who), *company]
    return found


def plan(folder: Path, found: dict, players: int, blocks: range) -> list[Game]:
    folder.mkdir(parents=True, exist_ok=True)
    salt = folder / "salt.txt"
    if not salt.exists():
        salt.write_text(secrets.token_hex(16))
    games = []
    for block in blocks:
        digest = hashlib.sha256(f"{salt.read_text()}:{players}:{block}".encode()).digest()
        seed = int.from_bytes(digest[:8], "little") >> 2
        for (table, who), lineup in found.items():
            games += _rotations(f"{players}p|{table}|{who}|{block}", table, seed, lineup, (who,))
    return games


def play(task) -> dict:
    row, result = play_game(task, record=True)
    players = len(result.seats)
    for seat, stats in zip(row["seats"], result.seats):
        seat["talk"] = vars(stats.talk)
    mix = [Counter() for _ in range(players)]
    trades = {"factory": [0, 0], "harbor": [0, 0]}  # containers and dollars
    for _, actor, move in result.record:
        kind = move["type"]
        mix[actor][f"{kind} {move['to']}" if kind == "Sail" else kind] += 1
        bought = move.get("bought") or (move.get("anchor") or {}).get("bought") or []
        store = trades["factory" if kind == "FactoryPurchase" else "harbor"]
        for price, _, n in bought:
            store[0] += n
            store[1] += price * n
    deals = Counter()
    for number, _, asked, given, _ in result.pacts:
        offer = result.talk[number][3]
        for term, kept in (("ask", asked), ("give", given)):
            if offer[term]:
                deals[f"{term} {offer[term][0]} {'open' if kept is None else 'kept' if kept else 'broken'}"] += 1
    row.update(mix=[dict(m) for m in mix], trades=trades, deals=dict(deals), speech=_speech(result, players),
               bids=[move["amount"] for _, _, move in result.record if move["type"] == "Bid" and move["amount"]],
               busiest=max(Counter((turn, speaker) for turn, _, speaker, _ in result.talk).values(), default=0))
    return row


def _speech(result, players: int) -> list[dict]:
    """What each seat opened in a game and what came of it. An offer to several players counts once."""
    said = [from_json(speaker, message) for _, _, speaker, message in result.talk]
    fates, found, before = {number: fate for number, *_, fate in result.pacts}, [Counter() for _ in range(players)], {}
    for number, (offer, (turn, *_)) in enumerate(zip(said, result.talk)):
        if offer.ask is None:
            continue
        mine, new = found[offer.speaker], not offer.simple or offer.group is not None
        for side, fate in fates.get(number, {}).items():         # by whose promise it was
            found[offer.to if side == "asked" else offer.speaker][fate] += 1
        if offer.group in (None, number) and offer.about is None:
            key = offer.speaker, offer.to, offer.ask.deed, offer.ask.color
            mine.update(offers=1, new=new, open=offer.is_open, again=turn - before.get(key, -999) < AGAIN * players)
            before[key] = turn
        if new:
            answer = next((m.act.value for m in said[number + 1:] if m.about == number), "none")
            mine.update({"new said": 1, "new " + answer: 1})
    return [dict(counts) for counts in found]


# The report

def _of(results: list[dict], players: int) -> dict:
    """{(table, who): {seed: [(row, seat under test)]}}, for deals that were played in every seat."""
    found = defaultdict(lambda: defaultdict(list))
    for r in results:
        if r["players"] == players:
            seat = next(i for i, s in enumerate(r["seats"]) if s["kind"] == "focus")
            found[r["format"], r["focus"][0]][r["seed"]].append((r, seat))
    return {key: {seed: rows for seed, rows in deals.items() if len(rows) == players} for key, deals in found.items()}


def _means(deals: dict, value) -> dict:
    return {seed: statistics.mean(value(r, seat) for r, seat in rows) for seed, rows in deals.items()}


def _paired(a: dict, b: dict) -> list[float]:
    return [a[seed] - b[seed] for seed in a if seed in b]


def _entropy(counts: Counter) -> float:
    n = sum(counts.values())
    return -sum(c / n * math.log2(c / n) for c in counts.values() if c) if n else 0.0


def _spread(r: dict) -> float:
    """How differently the seats play: the mean distance between their mixes of moves, 0 for the same and 1 for disjoint."""
    shares = [{kind: n / max(1, sum(mix.values())) for kind, n in mix.items()} for mix in r["mix"]]
    return statistics.mean(sum(abs(a.get(k, 0) - b.get(k, 0)) for k in {*a, *b}) / 2 for a, b in combinations(shares, 2))


FEATURES = {
    "turns": lambda r, _: r["turns"],
    "stalled games": lambda r, _: float(not r["finished"]),
    "variety of moves of a seat (bits)": lambda r, _: statistics.mean(_entropy(Counter(m)) for m in r["mix"]),
    "difference between seats (0 to 1)": lambda r, _: _spread(r),
    "containers bought from factories, a turn": lambda r, _: r["trades"]["factory"][0] / r["turns"],
    "containers bought in harbours, a turn": lambda r, _: r["trades"]["harbor"][0] / r["turns"],
    "price in the factory": lambda r, _: r["trades"]["factory"][1] / max(1, r["trades"]["factory"][0]),
    "price in the harbour": lambda r, _: r["trades"]["harbor"][1] / max(1, r["trades"]["harbor"][0]),
    "delivery bid": lambda r, _: statistics.mean(r["bids"] or [0]),
    "score of the winner": lambda r, _: max(r["scores"]),
    "winner ahead by": lambda r, _: sorted(r["scores"])[-1] - sorted(r["scores"])[-2],
}


def _talk_line(name: str, rows: list[tuple[dict, dict]]) -> str:
    """One bot at one table: what it says in a game, and how often either side of its deals is kept."""
    total = Counter()
    for _, seat in rows:
        total.update({k: v for k, v in seat["talk"].items() if k != "slowest"})
    games, turns = len(rows), sum(r["turns"] / r["players"] for r, _ in rows)
    said = sum(total[k] for k in ("offers", "counters", "accepts", "declines", "claims"))

    def kept(side):
        n = total[f"{side}_kept"] + total[f"{side}_broken"]
        return f"{total[f'{side}_kept'] / n:.0%} of {n / games:.1f}" if n else "-"
    return (f"| {name} | {total['offers'] / games:.1f} | {total['counters'] / games:.1f} | {total['accepts'] / games:.1f} | "
            f"{total['declines'] / games:.1f} | {total['claims'] / games:.1f} | {kept('asked')} | {kept('given')} | "
            f"{said / turns:.2f} | {total['refused'] / games:.1f} | {max(s['talk']['slowest'] for _, s in rows):.2f} |")


def report(results: list[dict]) -> str:
    lines = [f"# Does talking pay? {len(results)} games"]
    for players in sorted({r["players"] for r in results}):
        found = _of(results, players)
        fair = 1 / players
        tables = list(dict.fromkeys(table for table, _ in found))
        lines += ["", f"## {players} players, fair share {fair:.3f}", "",
                  "| table | bot | deals | win share | silent there | gain in win share | gain in margin |", "|---|---|---|---|---|---|---|"]
        for table in tables:
            plain = found.get((table, SILENT), {})
            for who in dict.fromkeys(w for t, w in found if t == table and w != SILENT):
                deals = found[table, who]
                win, still = _means(deals, win_share), _means(plain, win_share)
                gain = _paired(_means(deals, margin), _means(plain, margin))
                lines.append(f"| {table} | {who} | {len(deals)} | {fmt([*win.values()])} | {fmt([*still.values()])} | "
                             f"{fmt(_paired(win, still))} | {fmt(gain, 1)} |")
        for who in dict.fromkeys(w for _, w in found if w != SILENT):
            lines.append(_overall(found, who))
        for table in tables:
            if table.startswith(TALKERS):
                alone = _means(found.get((table, SILENT), {}), win_share)
                lines += ["", f"Silent among {players - 1} {table[len(TALKERS) + 1:]}: win share {fmt([*alone.values()])}, less the fair "
                          f"share {fmt([v - fair for v in alone.values()])} ({len(alone)} deals)."]
        lines += _play_style(found, tables) + _conduct(found, results, players)
    return "\n".join(lines) + "\n"


def _overall(found: dict, who: str) -> str:
    """All tables where somebody else talks, as one number for each deal."""
    gains = defaultdict(list)
    for (table, name), deals in found.items():
        if name == who and table != SILENT and (table, SILENT) in found:
            still = _means(found[table, SILENT], win_share)
            for seed, share in _means(deals, win_share).items():
                if seed in still:
                    gains[seed].append(share - still[seed])
    return f"| all that talk | {who} | {len(gains)} | | | {fmt([statistics.mean(g) for g in gains.values()])} | |"


def _play_style(found: dict, tables: list[str]) -> list[str]:
    """Tables where all talk against tables where nobody does, on the same deals."""
    lines, quiet = [], found.get((SILENT, SILENT), {})
    for table in tables:
        loud = found.get((table, table.split(":")[-1]), {}) if table.startswith(TALKERS) else found.get((table, SILENT), {})
        if table == SILENT or not loud or not quiet:
            continue
        what = "all seats talk" if table.startswith(TALKERS) else "the silent bot with these"
        lines += ["", f"### How the game changes at {table} ({what})", "", "| | nobody talks | here | change |", "|---|---|---|---|"]
        for name, value in FEATURES.items():
            a, b = _means(quiet, value), _means(loud, value)
            lines.append(f"| {name} | {statistics.mean(a.values()):.2f} | {statistics.mean(b.values()):.2f} | {fmt(_paired(b, a), 2)} |")
    return lines


def _conduct(found: dict, results: list[dict], players: int) -> list[str]:
    lines = ["", "### What is said, in a game", "", "| bot at table | offers | counters | takes | declines | claims | word kept when asked | "
             "word kept in return | messages in its turn | refused | slowest s |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    rows, cost = defaultdict(list), defaultdict(list)
    kinds = defaultdict(Counter)
    for r in results:
        if r["players"] != players:
            continue
        kinds[r["format"]].update(r["deals"])
        for seat in r["seats"]:
            cost[seat["name"]].append(seat)
            if seat["talk"]["calls"]:
                rows[f"{seat['name']} at {r['format']}"].append((r, seat))
    lines += [_talk_line(name, rows[name]) for name in sorted(rows)]
    lines += ["", "| bot at table | offers | with new parts | left open | asked again | new ones taken | answered by a counter | promises kept | broken | "
              "expired | never possible |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    speech = defaultdict(list)
    for r in results:
        for seat, counts in zip(r["seats"], r.get("speech", ())):
            if r["players"] == players and seat["talk"]["calls"]:
                speech[f"{seat['name']} at {r['format']}"].append(Counter(counts))
    for name, games in sorted(speech.items()):
        n = sum(games, Counter())
        part = lambda k: f"{n[k] / n['new said']:.0%}" if n["new said"] else "-"
        per = lambda k: f"{n[k] / len(games):.1f}"
        lines.append(f"| {name} | {per('offers')} | {per('new')} | {per('open')} | {per('again')} | {part('new accept')} | {part('new offer')} | "
                     + " | ".join(map(per, ("kept", "broken", "expired", "lapsed"))) + " |")
    busiest = max((r["busiest"] for r in results if r["players"] == players), default=0)
    lines += ["", f"Most messages of one seat in one turn: {busiest}.", "", "### Deals by kind (kept, broken, never due)", ""]
    for table, deals in kinds.items():
        names = sorted({key.rsplit(" ", 1)[0] for key in deals})
        if names:
            lines.append(f"- {table}: " + ", ".join(
                f"{name} {deals[name + ' kept']}/{deals[name + ' broken']}/{deals[name + ' open']}" for name in names))
    lines += ["", "### Cost and conduct", "", "| bot | seats | seconds a decision | CPU s a game | strikes | forfeits | first error |",
              "|---|---|---|---|---|---|---|"]
    for name, seats in sorted(cost.items()):
        error = next((e for s in seats for e in s["errors"]), "")
        lines.append(f"| {name} | {len(seats)} | {sum(s['think'] for s in seats) / max(1, sum(s['decisions'] for s in seats)):.3f} | "
                     f"{statistics.mean(s['cpu'] for s in seats):.1f} | {sum(s['strikes'] for s in seats)} | "
                     f"{sum(s['forfeited'] for s in seats)} | {error[-120:]!r} |")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("run", "report"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--bot", action="append", default=[], help="NAME=FOLDER, may be given more than once")
    parser.add_argument("--tables", default=",".join(TABLES))
    parser.add_argument("--blocks", type=int, default=20)
    parser.add_argument("--first", type=int, default=0, help="number of the first block")
    parser.add_argument("--players", type=int, default=4)
    parser.add_argument("--sims", type=int, default=0)
    parser.add_argument("--brain", default="house", help="of the partners: house or heuristic")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--minutes", type=float, default=None)
    parser.add_argument("--python", type=Path, default=None, help="the confined python, see arena/sandbox.py")
    args = parser.parse_args()
    out = args.folder / "games.jsonl"
    if args.what == "run":
        bots = {name: str(Path(path).resolve()) for name, path in (item.split("=", 1) for item in args.bot)}
        found = lineups(args.tables.split(","), bots, args.players, {"sims": args.sims} if args.sims else {}, args.brain)
        games = plan(args.folder, found, args.players, range(args.first, args.first + args.blocks))
        run(games, out, python=args.python and args.python.resolve(), workers=args.workers, local=args.python is None,
            time_control=PATIENT if args.sims else TimeControl(), play=play,
            deadline_seconds=args.minutes and args.minutes * 60)
    text = report(load(out))
    (args.folder / "report.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
