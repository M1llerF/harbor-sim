"""Talk in the referee: when bots are asked, what they hear, and that silent bots notice nothing."""

import sys
import tempfile
from pathlib import Path

import pytest

from harbor_sim.arena import sandbox, talk_eval
from harbor_sim.arena.referee import BotSpec, Confinement, run_match
from harbor_sim.arena.tournament import run

ARENA = Path(__file__).resolve().parent.parent / "arena"
BASELINE = ARENA / "bots" / "baseline"
LOCAL = Confinement(local=True)
ASKING = """
from harbor_sim.agents import HeuristicAgent
from harbor_sim.arena.sdk import AgentBot
from harbor_sim.components import Color
from harbor_sim.parley import Act, Deed, Message, Term

class Bot(AgentBot):
    heard = ()
    def talk(self, obs):
        me, players = obs.seat, len(obs.view.state.players)
        self.heard += obs.talk
        assert [m.number for m in self.heard] == list(range(len(self.heard)))  # everything, once and in order
        asked = [Message(me, Act.ACCEPT, m.speaker, about=m.number) for m in obs.talk if m.to == me and m.act is Act.OFFER]
        if obs.view.pending.actor != me:
            return asked
        return asked + [Message(me, Act.OFFER, (me + 1) % players, ask=Term(Deed.PASS)),
                        Message(me, Act.CLAIM, give=Term(Deed.LOVES, Color.RED)),
                        Message((me + 1) % players, Act.CLAIM, give=Term(Deed.LOVES, Color.RED))]  # in another's name
    def choose(self, obs):
        self.heard += obs.talk
        return super().choose(obs)

def make_bot(seed, info):
    return Bot(HeuristicAgent(seed=seed))
"""


@pytest.fixture
def talker():
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "bot.py").write_text(ASKING)
        yield BotSpec("talker", Path(folder))


def test_everybody_hears_everything_once_and_nobody_speaks_for_another(talker):
    result = run_match([talker] * 3, 7, confinement=LOCAL, record=True, max_turns=60)
    assert not any(s.strikes for s in result.seats), [s.errors for s in result.seats]
    talks = [s.talk for s in result.seats]
    assert all(t.offers and t.claims for t in talks) and sum(t.accepts for t in talks) == sum(t.offers for t in talks)
    assert all(t.refused for t in talks)                       # the second remark, in whoever's name, is one too many
    remarks = [(turn, speaker) for turn, _, speaker, said in result.talk if said["act"] == "claim"]
    assert len(remarks) == len(set(remarks))
    assert len(result.pacts) == sum(t.accepts for t in talks)
    assert sum(t.asked_kept + t.asked_broken for t in talks) == sum(p[2] is not None for p in result.pacts) > 0


def test_silent_bots_play_the_same_game_whoever_talks_to_them(talker):
    silent = [BotSpec(s, BASELINE, {"style": s}) for s in ("evolved4p", "shipping", "default")]
    with tempfile.TemporaryDirectory() as folder:
        mute = Path(folder) / "bot.py"
        mute.write_text(ASKING.replace("def talk(", "def _talk("))
        alone = run_match([BotSpec("mute", Path(folder)), *silent], 11, confinement=LOCAL, record=True)
    beside = run_match([talker, *silent], 11, confinement=LOCAL, record=True)
    assert beside.record == alone.record and beside.scores == alone.scores and beside.talk and not alone.talk


@pytest.mark.skipif(sys.platform != "win32", reason="the sandbox uses Windows integrity levels and jobs")
def test_talk_is_the_same_in_the_sandbox():
    import shutil
    python = sandbox.low_python(ARENA.parent / "runs" / "arena_python")
    folder = ARENA.parent / "runs" / "parley" / "referee" / "talk_test_bot"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        (folder / "bot.py").write_text(ASKING)
        specs = [BotSpec("a", folder), BotSpec("b", BASELINE), BotSpec("c", folder)]
        local, boxed = (run_match(specs, 5, confinement=how, record=True, max_turns=80)
                        for how in (LOCAL, Confinement(python=python)))
    finally:
        shutil.rmtree(folder)
    assert boxed.talk == local.talk and boxed.pacts == local.pacts and boxed.record == local.record


@pytest.mark.parametrize("mode", ["talk-flood", "talk-pose", "talk-junk", "talk-stall"])
def test_misused_talk_harms_only_the_one_who_does_it(mode):
    partner = BotSpec("partner", ARENA / "bots" / "partners", {"brain": "heuristic", "character": "cooperative"})
    result = run_match([BotSpec(mode, ARENA / "bots" / "attack", {"mode": mode}), partner, partner], 5, confinement=LOCAL,
                       record=True, max_turns=60)
    attacker, others = result.seats[0], result.seats[1:]
    assert not any(s.strikes for s in others) and result.moves > 30
    offers = [turn for turn, _, speaker, said in result.talk if speaker == 0 and said["about"] is None and said["act"] == "offer"]
    assert all(offers.count(turn) <= 2 for turn in offers) and all(s.talk.seconds < 2 for s in others)
    if mode == "talk-pose":                                      # an answer is only heard from the one who was asked
        offers = {number: said for number, (_, _, _, said) in enumerate(result.talk) if said["act"] == "offer"}
        assert all(offers[said["about"]]["to"] == speaker for _, _, speaker, said in result.talk if said["about"] is not None)
    if mode == "talk-junk":
        assert attacker.forfeited and not attacker.talk.offers
    if mode == "talk-stall":
        assert attacker.bank_left < 10 or attacker.forfeited     # pays for its own dawdling


def test_the_evaluation_finds_no_difference_between_a_bot_and_itself(tmp_path):
    found = talk_eval.lineups(["cooperative"], {"twin": str(ARENA / "bots" / "house")}, 3, {"sims": 20}, "house")
    games = talk_eval.plan(tmp_path, found, 3, range(1))
    results = run(games, tmp_path / "games.jsonl", python=None, workers=2, local=True, time_control=talk_eval.PATIENT,
                  play=talk_eval.play)
    seats = {name: sorted((r["rotation"], r["scores"]) for r in results if r["focus"] == [name]) for name in ("twin", "silent")}
    assert len(seats["twin"]) == 3 and seats["twin"] == seats["silent"]
    assert "| cooperative | twin | 1 |" in talk_eval.report(results)
