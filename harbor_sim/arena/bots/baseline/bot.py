"""Baseline bots for the arena: random, heuristic presets, and an unpredictable mix.

options: {"style": <name in presets.POOL>} or {"params": {HeuristicParams fields}}."""

import random

from harbor_sim.agents import HeuristicAgent, HeuristicParams, RandomAgent
from harbor_sim.arena.presets import STYLES, random_params
from harbor_sim.arena.sdk import AgentBot, legal


class Unpredictable:
    """New parameters every game, and a random move one time in ten."""

    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.inner = AgentBot(HeuristicAgent(random_params(self.rng, spread=0.5), seed))
        self.random = RandomAgent(seed + 1)

    def choose(self, obs):
        if self.rng.random() < 0.1:
            return self.random.choose(obs.view, legal(obs))
        return self.inner.choose(obs)


def make_bot(seed, info):
    options = info.options or {}
    if "params" in options:
        return AgentBot(HeuristicAgent(HeuristicParams(**options["params"]), seed))
    style = options.get("style", "evolved4p")
    if style == "random":
        return AgentBot(RandomAgent(seed))
    if style == "unpredictable":
        return Unpredictable(seed)
    return AgentBot(HeuristicAgent(STYLES[style], seed))
