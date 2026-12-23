"""The house bot as an arena entrant. The bot itself lives in harbor_sim/ai."""

from harbor_sim.ai.bot import HouseBot


def make_bot(seed, info):
    return HouseBot(seed, info)
