"""What a player learns about each rival during one game: do they talk, what do they accept, do they keep their word.

Everything starts from doubt and moves only with what everybody at the table has seen. Gains are in points of win chance."""

import math

import numpy as np

GREED = (-8.0, -3.0, -1.0, 0.0, 1.0, 2.0, 4.0, 99.0)      # the gain from which a rival says yes. The last one never does
GREED_PRIOR = (.30, .08, .12, .16, .13, .08, .06, .07)
WORDS = ("honest", "opportunist", "liar")
WORD_PRIOR = (.35, .35, .30)
SLOPE = 2.0                                              # points. Our guess of their gain is rough, and so is theirs
CROSSED = 0.1                                             # how likely somebody stays away from whoever bought first what they had agreed on. Bots: 0.02
# What shows it: a word against them, and whether they buy from them in the next two rounds. (if so, if not. 80 games of bots)
SHOWS = {"word": (0.4, 0.04), "bought": (0.03, 0.26), "kept away": (0.97, 0.74)}
SLIP = 0.07                                              # anybody may do anything once


def squash(x):
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, x))))


def squashes(x):
    return 1 / (1 + np.exp(-np.clip(x, -30.0, 30.0)))


def normal(row):
    total = sum(row)
    return [x / total for x in row]


class Rival:
    def __init__(self, word_prior=WORD_PRIOR):
        self.greed, self.word = list(GREED_PRIOR), list(word_prior)
        self.spoke = False                                # said anything at all
        self.ignored = 0                                  # offers of ours without any answer
        self.taken = self.refused = self.kept = self.broken = 0
        self.truth = [0.4, 2.0]                           # claims that looked true, and false
        self.claimed = {}                                 # what they said of whom: saying it again proves nothing
        self.answers = CROSSED                            # how likely they answer somebody who crosses a deal of theirs
        self.streak = 0                                   # refusals in a row
        self.rest_until = 0                               # after a refusal we leave them alone for a while

    @property
    def hopeless(self):
        """Broke their word at least twice, and twice as often as they kept it: not worth another offer."""
        return self.broken >= 2 and self.broken >= 2 * self.kept

    @property
    def silent(self):
        return not self.spoke and self.ignored >= 1

    def accepts(self, gain):
        """How likely they are to take a deal that seems to give them `gain`."""
        return sum(w * self._yes(g, gain) for w, g in zip(self.greed, GREED))

    def accept_all(self, gains):
        """accepts() for many gains at once."""
        w = np.array(self.greed)
        return (SLIP + (1 - 2 * SLIP) * squashes((gains[:, None] - np.array(GREED[:-1])) / SLOPE)) @ w[:-1] + .02 * w[-1]

    def keep_all(self, costs):
        """keeps() for many costs at once, when they would not do it anyway."""
        costs = np.maximum(0.0, costs)
        return self.word[0] * .94 + self.word[1] * squashes((0.6 - costs) / 0.6) + self.word[2] * .08

    @staticmethod
    def _yes(greed, gain):
        return SLIP + (1 - 2 * SLIP) * squash((gain - greed) / SLOPE) if greed < 90 else 0.02

    def answered(self, gain, yes):
        self.greed = normal([w * (self._yes(g, gain) if yes else 1 - self._yes(g, gain)) for w, g in zip(self.greed, GREED)])
        # A word is cheap for those who don't mean to keep it. Honest people say no to what hurts them.
        fair = .08 + .62 * squash((gain + 1) / SLOPE)
        self.word = normal([w * (p if yes else 1 - p) for w, p in zip(self.word, (fair, .85, .95))])
        self.taken += yes
        self.refused += not yes

    @staticmethod
    def _keeps(cost):
        return 0.94, squash((0.6 - cost) / 0.6), 0.08

    def keeps(self, cost=1.0, natural=0.0):
        """How likely they do what they promised, when it costs them `cost` and they would do it anyway with `natural`."""
        return natural + (1 - natural) * sum(w * k for w, k in zip(self.word, self._keeps(cost)))

    def acted(self, kept, cost=1.0, natural=0.3):
        like = [natural + (1 - natural) * k for k in self._keeps(cost)]
        self.word = normal([w * (x if kept else 1 - x) + 0.004 for w, x in zip(self.word, like)])
        self.kept += kept
        self.broken += not kept

    def crossed(self, shown):
        """What they did after somebody had crossed a deal of theirs, one of SHOWS."""
        so, not_so = SHOWS[shown]
        self.answers = self.answers * so / (self.answers * so + (1 - self.answers) * not_so)

    @property
    def truthful(self):
        return self.truth[0] / sum(self.truth)
