"""The talking half of the house bot: weighs deals, follows promises, learns about rivals and searches with all of it.

A deal is weighed by playing it out in imagined games where both sides keep it, one side breaks it, or nobody agreed.
Gains are in points of win chance (0 to 100). `talker.py` feeds it from the game."""

from __future__ import annotations

import ctypes as ct
import random
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from ..components import COLORS, SCORING_CARDS
from ..feelings import Feelings
from ..parley import COUNTERS, Act, Deed, Message, Term
from ..state import Side
from . import bridge
from .people import Rival, squashes

DEEDS = (Deed.SELL, Deed.MAKE, Deed.BUY, Deed.SHIP, Deed.BID, Deed.PASS, Deed.SHUN, Deed.RUSH, Deed.LOWER, Deed.VISIT, Deed.YIELD)
SELL, MAKE, BUY, SHIP, BID, PASS, SHUN, RUSH, LOWER, VISIT, YIELD = range(11)
KNOWN = 8                                                 # the deeds that the network has learnt. The others are played out
NEW_IDEAS, NEW_CHANCE = 2, 0.35                           # how many offers of the other kinds are played out as well, and how often
SIDES = (Side.FACTORY, Side.HARBOR)
NONE = (-1, 0, 0, 0, 0, 0, 0, 1)
OPEN, BROKEN, KEPT, VOID = -1, 0, 1, 2
DEALS = Path(__file__).resolve().parent / "deals.npz"
GUESS_ERROR = 4.5                                         # of the network, in points
LOYAL = 10.0                                              # points for our word from which we always mean it
ROW = 14                                                  # numbers per deal in house_deals
P = lambda a: a.ctypes.data_as(ct.c_void_p)


class NTerm(ct.Structure):
    _pack_, _layout_ = 1, "ms"
    _fields_ = [(n, ct.c_int8) for n in ("deed", "color", "side", "price", "seat", "count", "who", "turns", "trade")]


class Duty(ct.Structure):
    _pack_, _layout_ = 1, "ms"
    _fields_ = [("t", NTerm), ("since", ct.c_int16), ("after", ct.c_int8), ("state", ct.c_int8), ("left", ct.c_int8),
                ("able", ct.c_int8), ("chance", ct.c_float)]


@dataclass
class Policy:
    """How it talks. Numbers found by self play."""
    offer_margin: float = 0.7        # expected gain from which an offer is worth making
    accept_margin: float = 0.3
    first_margin: float = 1.5        # the same when we have to go first and trust them for the rest
    liars: float = 0.55              # share of liars we expect before we know somebody
    counter_edge: float = 0.8        # how much better a counter offer must be than a plain yes
    trust: float = 1.5               # what a kept promise is worth to us at the start of the game, in points
    offers: int = 2                  # a turn, each to another rival
    least_hope: float = 0.3          # makes no offer that is less likely to be taken
    rest: int = 1                    # rounds without offers to a rival who said no
    seconds: float = 0.09            # for playing deals out, per call. 0: trust the network alone
    share: float = 1.0               # of offers that are made at all when they look good
    use_claims: bool = True          # believe others' claims a little
    claim: float = 0.12              # chance per own turn to make a remark, when there is one worth making
    lie: float = 0.5                 # share of remarks about our colours that are lies
    warn: bool = True                # warns the table of a leader
    warmth: float = 0.5              # points by which a friend is asked before others


def to_native(term, who):
    """A term as the engine has it: deed, colour, side, price, seat, count, whose it is and its turns."""
    if term is None:
        return NONE
    return (DEEDS.index(term.deed), 0 if term.color is None else COLORS.index(term.color), int(term.side is Side.HARBOR),
            term.price or 0, 0 if term.seat is None else term.seat, term.count, who, term.turns)


def from_native(t):
    if t[0] < 0:
        return None
    deed, color, side, price, seat, count, _, turns = t
    return Term(DEEDS[deed], COLORS[color] if deed in (SELL, MAKE, BUY, SHIP, RUSH) else None, SIDES[side] if deed in (SELL, LOWER) else None,
                price if deed in (SELL, BUY, BID, LOWER) else None, seat if deed in (BUY, BID, SHUN, VISIT, YIELD) else None, count, turns)


def pair(ask, give, since, chances=(1.0, 1.0)):
    """Both halves in the order they are due, and whether the second was asked for (goods come before their sale)."""
    make = lambda t, p, after, trade: Duty(NTerm(*t, trade), since, after, OPEN, chance=p)
    if give[0] < 0:
        return (make(ask, chances[0], -1, 0), make(NONE, 0, -1, 0)), False
    trade = any(g[0] in (SELL, MAKE) and b[0] == BUY and g[1] == b[1] for g, b in ((ask, give), (give, ask)))
    turned = trade and ask[0] == BUY
    (a, p), (b, q) = ((give, chances[1]), (ask, chances[0])) if turned else ((ask, chances[0]), (give, chances[1]))
    return (make(a, p, -1, 0), make(b, q, 0, int(trade))), turned


ROWS = np.dtype([(n, "i1") for n in ("deed", "color", "side", "price", "seat", "count", "who", "turns", "trade")]
                + [("since", "<i2"), ("after", "i1"), ("state", "i1"), ("left", "i1"), ("able", "i1"), ("chance", "<f4")])


def pairs(asks, gives, since):
    """pair() for many deals at once: rows of two duties, and which were turned round."""
    goods = lambda a, b: np.isin(a[:, 0], (SELL, MAKE)) & (b[:, 0] == BUY) & (a[:, 1] == b[:, 1])
    turned = goods(gives, asks)
    trade = turned | goods(asks, gives)
    out = np.zeros((len(asks), 2), dtype=ROWS)
    first, second = np.where(turned[:, None], gives, asks), np.where(turned[:, None], asks, gives)
    for k, name in enumerate(ROWS.names[:8]):
        out[name][:, 0], out[name][:, 1] = first[:, k], second[:, k]
    out["trade"][:, 1] = trade
    out["since"], out["state"], out["chance"] = since, OPEN, 1.0
    out["after"][:, 0] = -1
    return out, turned


class Deal:
    """An agreement at the table. `cost` and `natural`: what keeping it costs its owners, and how likely they do it anyway."""
    def __init__(self, offer, turn):
        self.offer, self.sides = offer, (offer.speaker, offer.to)
        self.ask, self.give = to_native(offer.ask, offer.to), to_native(offer.give, offer.speaker)
        self.duties, self.turned = pair(self.ask, self.give, turn)
        self.duties = (Duty * 2)(*self.duties)
        self.size = 1 if self.give[0] < 0 else 2
        self.cost, self.natural = [1.0, 1.0], [0.3, 0.3]

    @property
    def over(self):
        return all(d.state != OPEN for d in self.duties[:self.size])


_ready = False


def load_deals(lib):
    global _ready
    if not _ready:
        z = np.load(DEALS)
        lib.house_deal_net(int(z["h"][0]), int(z["h"][1]), P(z["w"].astype(np.float32)))
        _ready = True


def flatten(deals):
    if isinstance(deals, np.ndarray):
        return P(deals)
    return (Duty * (2 * max(1, len(deals))))(*[d for p in deals for d in p])


def unknown(pairs):
    """For every pair of duties whether the network has not learnt one of its deeds."""
    deeds = pairs["deed"] if isinstance(pairs, np.ndarray) else np.array([[d.t.deed for d in p] for p in pairs])
    return (deeds >= KNOWN).any(axis=1)


def column(grid, color):
    return sum(row[color] for row in grid)


class Brain:
    def __init__(self, seat, players, population, seed, policy=None, feelings=None):
        self.lib = bridge.load()
        self.lib.house_keeps.restype = ct.c_int
        self.seat, self.players, self.population = seat, players, population
        self.rng = random.Random(seed)
        self.policy = policy or Policy()
        self.feelings = feelings or Feelings()
        self.rivals = ct.create_string_buffer(self.lib.house_rivals_size())
        self.memory = ct.create_string_buffer(self.lib.house_memory_size())
        self.lib.house_memory_init(self.memory)
        self.people = {i: self._stranger(i) for i in range(players) if i != seat}
        self.said = []                                    # every message heard, by number
        self.deals = []                                   # still running
        self.waiting = {}                                 # our open offers: by number, the gain for them and for us
        self.answered = set()
        self.last_offer = {}                              # what we asked last of each rival, not to say it twice
        self.warned = -99
        load_deals(self.lib)

    def _stranger(self, seat):
        """What it thinks of somebody before the first word: friends are believed sooner."""
        liars = min(.9, max(.1, self.policy.liars - .4 * self.feelings[seat]))
        return Rival(((1 - liars) / 2, (1 - liars) / 2, liars))

    # What everybody saw and heard.

    def begin(self, state):
        self.lib.house_rivals_init(ct.byref(state), self.seat, len(self.population), self.rivals)

    def observe(self, seen, actor, move):
        """Learns cards and styles from a move, made in the state `seen`."""
        self.lib.house_rivals_observe(ct.byref(seen), actor, ct.byref(move), P(self.population), len(self.population), self.rivals)

    def moment(self, state):
        """What `follow` has to know of the position before a move."""
        return self.lib.house_moment(ct.byref(state))

    def follow(self, turn, before, actor, move, after):
        """Who kept their word, after every move."""
        for deal in self.deals:
            states = [d.state for d in deal.duties]
            self.lib.house_follow(deal.duties, deal.size, turn, before, actor, ct.byref(move), ct.byref(after))
            for k in range(deal.size):
                d = deal.duties[k]
                if d.state != states[k] and d.state in (KEPT, BROKEN) and d.t.who != self.seat:
                    self.people[d.t.who].acted(d.state == KEPT, deal.cost[k], deal.natural[k])
                    if self.seat in deal.sides:
                        self.feelings.settled(d.t.who, d.state == KEPT)
        self.deals = [deal for deal in self.deals if not deal.over]

    def hear(self, messages, state):
        for m in messages:
            while len(self.said) <= m.number:
                self.said.append(None)
            self.said[m.number] = m
            if m.about is not None:
                self.answered.add(m.about)
            offer = self.said[m.about] if m.about is not None else None
            if m.speaker != self.seat:
                self.people[m.speaker].spoke = True
            elif m.act is Act.OFFER and m.number not in self.waiting:      # our own offer, now with its number
                self.waiting[m.number] = self.expected.get(m.to, (0.0, 0.0))
            if m.about in self.waiting:
                theirs, _ = self.waiting.pop(m.about)
                rival = self.people[m.speaker]
                rival.answered(theirs, m.act is Act.ACCEPT)
                if m.act is Act.DECLINE:
                    rival.rest_until = m.turn + self.policy.rest * self.players
            if m.act is Act.ACCEPT and offer is not None and offer.simple:      # (the engine has no words for the rest yet)
                deal = Deal(offer, m.turn)
                self.deals.append(deal)
                if self.seat in deal.sides:
                    self._study(deal, state)
            elif m.act is Act.CLAIM and m.speaker != self.seat and self.policy.use_claims:
                self._believe(m)
        for number in [n for n in self.waiting if n < len(self.said) and self.said[n] is not None]:
            offer = self.said[number]
            if state.turn - offer.turn >= 1:              # a talker answers at once, a person within their next turn
                if state.turn - offer.turn > self.players or not self.people[offer.to].spoke:
                    self.waiting.pop(number)
                    self.people[offer.to].ignored += 1

    def _believe(self, m):
        """A claim about a card is weak evidence, as strong as its speaker has been truthful."""
        if m.give.deed not in (Deed.LOVES, Deed.HATES) or m.give.seat is not None:
            return
        rival, color, row = self.people[m.speaker], m.give.color, 0 if m.give.deed is Deed.LOVES else 4
        fits = [card[row] is color for card in SCORING_CARDS]
        belief = self.cards()[m.speaker]
        looks = sum(b for b, fit in zip(belief, fits) if fit)
        honest = rival.truthful
        rival.truth[0] += looks if looks > .3 or looks < .1 else .2       # judged by what their play has shown so far
        rival.truth[1] += 1 - looks if looks > .3 or looks < .1 else .2
        like = np.array([honest + (1 - honest) * .2 if fit else (1 - honest) * .2 for fit in fits], dtype=np.float64)
        self.lib.house_rivals_hint(self.rivals, m.speaker, P(like))

    def cards(self):
        out = np.zeros((5, 5), dtype=np.float32)
        self.lib.house_rivals_read(self.rivals, P(out), None)
        return out

    # Weighing.

    def weigh(self, state, pairs, seconds, sims=100000, turns=None):
        """Gains in points per seat for each pair of duties, over what happens without it. Row 0: the chances without a deal."""
        if self.deadline and seconds > 0:                 # the arena stops a call of talk() after 0.3 s
            seconds = min(seconds, max(1e-3, self.deadline - time.perf_counter()))
        flat = flatten(pairs)
        held, n, _ = self._standing()
        out = np.zeros((len(pairs) + 1, ROW))
        longest = max((d.turns for d in ([d.t for p in pairs for d in p] if not isinstance(pairs, np.ndarray) else [])), default=1)
        until = state.turn + (turns or (longest + 1) * self.players + 2)
        done = self.lib.house_deals(ct.byref(state), self.rivals, self.memory, P(self.population), len(self.population), self.seat, held, n,
                                    flat, len(pairs), until, sims, ct.c_double(seconds), ct.c_uint64(self.rng.getrandbits(62)), P(out))
        out[:, :10] *= 100
        return out, done

    def _standing(self):
        """The running deals as duties, with the chance that a rival keeps theirs, and what keeping ours is worth to us.
        The more our word is worth to us, the more often we keep it in our own imagined games."""
        duties, trust = [], []
        for deal in self.deals[-6:]:
            base = len(duties)
            for k in range(deal.size):
                d = Duty.from_buffer_copy(deal.duties[k])
                if d.after >= 0:
                    d.after = base
                mine = d.t.who == self.seat
                stake = self._stake(deal.sides[deal.sides[0] == d.t.who]) if mine else 0.0
                d.chance = min(1.0, stake / LOYAL) if mine else self.people[d.t.who].keeps(deal.cost[k], deal.natural[k])
                duties.append(d)
                trust.append(stake / 100)
        return (Duty * max(1, len(duties)))(*duties), len(duties), np.array(trust + [0.0], dtype=np.float32)

    def _stake(self, to):
        """What our word to them is worth now, in points: less as the game runs out, nothing if nobody listens."""
        if not any(r.spoke for r in self.people.values()):
            return 0.0
        return self.policy.trust * self.left * max(0.0, 1 + self.feelings[to])

    left = 1.0
    expected = {}
    deadline = None

    def _see(self, state):
        a = sorted(state.supply)
        self.left = min(1.0, 1.3 * (a[0] + a[1]) / (2 * state.total))

    def _study(self, deal, state):
        """What keeping its halves costs their owners, and how often they would do it unasked."""
        a, b = deal.sides
        other = b if a == self.seat else a
        first, second = deal.duties[0].t.who, deal.duties[1].t.who
        single = Duty.from_buffer_copy(deal.duties[0]), Duty(NTerm(*NONE, 0), state.turn, -1, OPEN, chance=1.0)
        both, alone = self.guess(state, [tuple(deal.duties), single], [other, other])
        of = lambda row, who: row[0] if who == self.seat else row[1]
        deal.cost[0], deal.natural[0] = -of(alone, first), both[2]
        if deal.size > 1:
            deal.cost[1], deal.natural[1] = of(alone, second) - of(both, second), both[3]

    def guess(self, state, pairs, others):
        """The network's opinion of each deal: our gain, theirs, and how likely each half happens anyway. It has none of the
        deeds that it has not learnt."""
        flat = flatten(pairs)
        who, out = np.array(others, dtype=np.int32), np.zeros((len(pairs), 4), dtype=np.float32)
        self.lib.house_deal_guess(ct.byref(state), self.rivals, self.seat, flat, P(who), len(pairs), P(out))
        out[:, 2:] = out[:, 2:].clip(.02, .98)
        out[unknown(pairs)] = 0, 0, .3, .3
        return out.astype(float)

    def judge(self, state, pairs, others, seconds):
        """The network's opinion, corrected by playing the deals out for a while."""
        out = self.guess(state, pairs, others)
        if seconds > 0.004:
            played, sims = self.weigh(state, pairs, seconds)
            for k, other in enumerate(others):
                for column_, seat in ((0, self.seat), (1, other)):
                    error = max(0.6, played[k + 1][5 + seat], 6 / max(1, sims) ** .5)
                    w = GUESS_ERROR ** 2 / (GUESS_ERROR ** 2 + error ** 2)
                    out[k][column_] = w * played[k + 1][seat] + (1 - w) * out[k][column_]
            strange = unknown(pairs)
            out[strange, 2:] = played[1:][strange, 12:14].clip(.02, .98)
        return out

    # What could be asked, and what could be given for it.

    def _terms(self, s, who, other, leader):
        """Things `who` could do that touch `other`, as native terms."""
        A, B, out = s.p[who], s.p[other], []
        load = sum(B.cargo)
        if load:                                          # bids on their next delivery
            rich = A.cash + (10 if A.loans < 2 else 0)
            out += [(BID, 0, 0, v, other, 1, who) for v in sorted({round(load * k) for k in (1.5, 2.5, 3.2, 4, 5)}) if 3 <= v <= rich]
        room, hold = A.wh - sum(map(sum, A.hd)) - A.hres, 5 - sum(A.cargo)
        for c in range(5):                                # buys from them
            f, h = column(B.fd, c), column(B.hd, c)
            if f and room > 0:
                low = next(i + 1 for i in range(4) if B.fd[i][c])
                out.append((BUY, c, 0, low, other, 1, who))
                if f > 1 and room > 1:
                    out.append((BUY, c, 0, max(low, 3), other, 2, who))
            elif h and hold > 0:
                low = next(i + 2 for i in range(5) if B.hd[i][c])
                out.append((BUY, c, 0, low, other, 1, who))
                if h > 1 and hold > 1:
                    out.append((BUY, c, 0, max(low, 5), other, 2, who))
        for c in range(5):                                # sells to them
            if (A.fac >> c & 1 and s.supply[c]) or column(A.fd, c):
                out += [(SELL, c, 0, v, 0, 1, who) for v in (1, 2)]
            if column(A.hd, c):
                low = next(i + 2 for i in range(5) if A.hd[i][c])
                out += [(SELL, c, 1, v, 0, 1, who) for v in (low - 1, low - 2) if v >= 2]
            if A.cargo[c]:
                out.append((SHIP, c, 0, 0, 0, 1, who))
        if s.aOn[0] or any(s.cashLot[i] >= 4 for i in range(3)) or any(sum(s.conLot[i]) >= 2 for i in range(3)):
            out.append((PASS, 0, 0, 0, 0, 1, who))
        if leader not in (who, other):
            out.append((SHUN, 0, 0, 0, leader, 1, who))
        return out

    def _ideas(self, s, rival, leader):
        """(ask, give) worth a first look with one rival."""
        asks, gives = self._terms(s, rival, self.seat, leader), self._terms(s, self.seat, rival, leader)
        me = self.seat
        for c in range(5):                                # a sale with both halves
            if (s.p[rival].fac >> c & 1 and s.supply[c]) or column(s.p[rival].fd, c):
                gives.append((BUY, c, 0, 2, rival, 1, me))
            if (s.p[me].fac >> c & 1 and s.supply[c]) or column(s.p[me].fd, c):
                asks.append((BUY, c, 0, 2, me, 1, rival))
        return [(*t, 1) for t in dict.fromkeys(asks)], [(*t, 1) for t in dict.fromkeys(gives)]

    def _new_ideas(self, s, rival, leader):
        """(ask, give) of the kinds that the network does not know, or that run for longer."""
        me, A, B, found = self.seat, s.p[self.seat], s.p[rival], []
        top = lambda q: next((i + 2 for i in range(4, -1, -1) if sum(q.hd[i])), 0)
        away = lambda q, owner: not (q.loc == 3 and q.harb == owner) and sum(q.cargo) < 5
        if top(B) > 2 and away(A, rival):                 # cheaper goods for a visit
            found.append(((LOWER, 0, 1, top(B) - 1, 0, 1, rival, 1), (VISIT, 0, 0, 0, rival, 1, me, 1)))
        if top(A) and away(B, me):                        # and the other way round
            give = (LOWER, 0, 1, top(A) - 1, 0, 1, me, 1) if top(A) > 2 else (YIELD, 0, 0, 0, rival, 1, me, 1)
            found.append(((VISIT, 0, 0, 0, me, 1, rival, 1), give))
        if any(s.aOn[k] and s.aWho[k] == me for k in (0, 1)):
            found.append(((YIELD, 0, 0, 0, me, 1, rival, 1), (YIELD, 0, 0, 0, rival, 1, me, 1)))
        if leader not in (me, rival):                     # a longer boycott
            found.append(((SHUN, 0, 0, 0, leader, 1, rival, 3), (SHUN, 0, 0, 0, leader, 1, me, 3)))
        return found

    def _leader(self, state):
        win, margin = np.zeros(5, dtype=np.float32), np.zeros(5, dtype=np.float32)
        self.lib.house_net_eval(ct.byref(state), P(win), P(margin))
        return max((float(win[i]), i) for i in range(self.players) if i != self.seat)[1], win

    def propose(self, state, rivals, seconds):
        """The best offer to each of these rivals, best first: (score, rival, ask, give, their gain, our gain)."""
        leader, _ = self._leader(state)
        deals = []
        for r in rivals:
            asks, gives = self._ideas(state, r, leader)
            for a in asks:
                deals.append((r, a, NONE))
                for g in gives:
                    if (a[0], g[0]) in ((BUY, SELL), (SELL, BUY)) and a[1] == g[1]:
                        if a[0] == BUY:                   # "buy my red, I sell it for $2"
                            deals.append((r, (*a[:3], g[3], *a[4:]), g))
                        else:
                            deals.append((r, a, (*g[:3], a[3], *g[4:])))
                    elif not (a[0] == g[0] and (a[1] == g[1] or a[0] == SHIP)) or a[0] in (PASS, SHUN):
                        deals.append((r, a, g))
        deals = list(dict.fromkeys(deals))
        if not deals:
            return []
        ranked = self._rank(state, deals, 0)
        best, seen = [], set()
        for k in np.argsort(-ranked[:, 0]):
            r, a, g = deals[k]
            key = r, a[0], a[1], g[0]                     # different ideas, not one with ten prices
            if ranked[k][0] <= 0 or len(best) == 8:
                break
            if key not in seen and self.last_offer.get(r) != deals[k]:
                seen.add(key)
                best.append(k)
        chosen = [deals[k] for k in best]
        if seconds > 0.02 and self.rng.random() < NEW_CHANCE:
            fresh = [(r, *idea) for r in rivals for idea in self._new_ideas(state, r, leader)]
            fresh = [deal for deal in fresh if self.last_offer.get(deal[0]) != deal]
            chosen += self.rng.sample(fresh, min(NEW_IDEAS, len(fresh)))
        if not chosen:
            return []
        scores = self._rank(state, chosen, seconds) if seconds > 0.004 else [ranked[k] for k in best]
        found = {}
        for (score, theirs, ours), deal in sorted(zip(scores, chosen), key=lambda x: -x[0][0]):
            found.setdefault(deal[0], (float(score), *deal, float(theirs), float(ours)))
        return sorted(found.values(), key=lambda f: -f[0] - self.policy.warmth * self.feelings[f[1]])

    def _rank(self, state, deals, seconds):
        """(expected gain of making the offer, their gain, ours) for each (rival, ask, give)."""
        n = len(deals)
        who = np.array([d[0] for d in deals], dtype=np.int32)
        asks, gives = np.array([d[1] for d in deals], dtype=np.int8), np.array([d[2] for d in deals], dtype=np.int8)
        both, turned = pairs(asks, gives, state.turn)
        alone = both.copy()
        alone["deed"][:, 1] = -1
        rows = self.judge(state, np.concatenate([both, alone]), np.concatenate([who, who]), seconds)
        both, alone, lonely = rows[:n], rows[n:], gives[:, 0] < 0
        both[lonely] = alone[lonely]
        out = np.zeros((n, 3))
        for r in set(who.tolist()):
            m, rival, stake = who == r, self.people[r], self._stake(r)
            b, a = both[m], alone[m]
            # We go first: our half for sure, theirs if they keep their word.
            lead = a[:, 0] + rival.keep_all(a[:, 1] - b[:, 1]) * (b[:, 0] - a[:, 0])
            # They go first. What helps them they do without us. Later we do our part, or we don't.
            anyway = np.maximum(a[:, 2], squashes((a[:, 1] - 0.8) / 0.5))
            ours = rival.keep_all(-a[:, 1]) * ((1 - anyway) * a[:, 0] + np.maximum(b[:, 0] - a[:, 0], np.where(lonely[m], 0.0, -stake)))
            ours = np.where(turned[m], lead, ours)
            yes = rival.accept_all(b[:, 1])
            out[m] = np.stack([np.where(yes > self.policy.least_hope, yes * ours, -9.0), b[:, 1], ours], axis=1)
        return out

    # Speaking.

    def speak(self, state, open_offers, my_turn, seconds=None):
        """What we say now. `open_offers`: those that wait for our answer."""
        self._see(state)
        said, p = [], self.policy
        for offer in open_offers:
            said.append(self.answer(state, offer, p.seconds if seconds is None else seconds))
        if my_turn and not said:
            said += self._open(state, p.seconds if seconds is None else seconds)
        return said

    def _open(self, state, seconds):
        p, said = self.policy, []
        pending = {self.said[n].to for n in self.waiting if n < len(self.said) and self.said[n]}
        free = [i for i, r in self.people.items() if not r.silent and not r.hopeless and i not in pending and r.rest_until <= state.turn
                and r.greed[-1] < .75 and not any(self.seat in d.sides and i in d.sides for d in self.deals)]
        if free and self.left > .05 and self.rng.random() < p.share:
            for score, r, a, g, theirs, ours in self.propose(state, free, seconds)[:p.offers]:
                if score > p.offer_margin:
                    said.append(self._offer(r, a, g, None, theirs, ours))
        if p.claim and self.rng.random() < p.claim:
            said += self._remark(state)
        return said

    def _offer(self, r, a, g, about, theirs, ours):
        self.last_offer[r] = r, a, g
        self.expected = {**self.expected, r: (theirs, ours)}
        return Message(self.seat, Act.OFFER, r, from_native(a), from_native(g), about)

    def depth(self, offer):
        return 0 if offer.about is None else 1 + self.depth(self.said[offer.about])

    def answer(self, state, offer, seconds):
        p, r = self.policy, offer.speaker
        no, yes = (Message(self.seat, act, r, None, None, offer.number) for act in (Act.DECLINE, Act.ACCEPT))
        if not offer.simple:
            return no
        rival, turn, stake = self.people[r], state.turn, self._stake(r)
        ask, give = to_native(offer.ask, self.seat), to_native(offer.give, r)
        built, turned = pair(ask, give, turn)
        both, alone = self.judge(state, [built, (built[0], Duty(NTerm(*NONE, 0), turn, -1, OPEN, chance=1.0))], [r, r], seconds * .4)
        if turned:                                        # they go first, so a yes costs us nothing
            keep = rival.keeps(max(0.0, -alone[1]))
            honest, sly = keep * both[0], keep * (alone[0] - .7 * max(0.0, stake))
        else:
            keep = rival.keeps(max(0.0, alone[1] - both[1])) if give[0] >= 0 else 0.0
            honest, sly = alone[0] + keep * (both[0] - alone[0]), 0.0
        value = max(honest, sly)
        enough = p.accept_margin if turned or give[0] < 0 else p.first_margin
        counter = None
        if self.depth(offer) < COUNTERS and value < 6 and not rival.hopeless:
            counter = next(iter(self.propose(state, [r], seconds * .6)), None)
        if counter and counter[0] > max(p.offer_margin, value + p.counter_edge if value > enough else 0):
            _, _, a, g, theirs, ours = counter
            if (a, g) != (give, ask):
                return self._offer(r, a, g, offer.number, theirs, ours)
        return yes if value > enough else no

    def _remark(self, state):
        """A warning about the leader, or a word about our colours that may be true."""
        if not any(r.spoke for r in self.people.values()) or state.turn - self.warned < 4 * self.players:
            return []
        self.warned = state.turn
        _, win = self._leader(state)
        rank = sorted(range(self.players), key=lambda i: -win[i])
        chance = 100 * float(win[rank[0]])
        if self.policy.warn and chance > 140 / self.players:
            seat = rank[0] if rank[0] != self.seat else rank[1]      # who leads talks about somebody else
            return [Message(self.seat, Act.CLAIM, None, None, Term(Deed.LEADS, seat=seat))]
        card = SCORING_CARDS[state.p[self.seat].card]
        color = self.rng.choice(card[2:]) if self.rng.random() < self.policy.lie else card[0]
        return [Message(self.seat, Act.CLAIM, None, None, Term(Deed.LOVES, color=color))]

    # Playing.

    def choose(self, state, settings, top=5):
        """The search of the house bot, with the running deals in it. `settings`: a SearchSettings."""
        self._see(state)
        cfg = np.array([*asdict(settings).values(), 0, 0, 0], dtype=np.float64)
        best, report = bridge.NMove(), np.zeros(4)
        moves, stats = (bridge.NMove * top)(), np.zeros((top, 2))
        duties, n, trust = self._standing()
        self.lib.house_search(ct.byref(state), self.rivals, self.memory, P(self.population), len(self.population), P(cfg),
                              ct.c_uint64(self.rng.getrandbits(63)), ct.byref(best), P(report), top, moves, P(stats), duties, n, P(trust))
        self.report = report, moves, stats
        return best
