"""The window's questions and lists as panels (panels.py): a new game's settings, the turn to confirm, the
final scores, the keyboard shortcuts, and a plain question or message."""

from __future__ import annotations

import random
from typing import Callable, Mapping, Optional

from .. import components as C
from ..interact import describe, wording
from ..interact.bots import BOT_KINDS, HOUSE_BOT, PERSON
from ..interact.recap import Goods, Recap
from ..interact.session import GameConfig, GameSession
from ..interact.table_talk import PERSONAS
from ..moves import EndTurn
from ..parley import BROKEN
from ..zones import ZoneKind
from .art_layout import SEATS
from .bargaining import ended
from .panels import Button, Entry, Item, Panel, Pick, Row, Table, Told, Two, Words

STORE = {ZoneKind.FACTORY_LOT: "factory store", ZoneKind.HARBOR_LOT: "harbor store"}
LENGTHS = tuple(C.CONTAINERS_PER_COLOR)
# The brains at a new table, for the most cunning character first: one house bot, as several of them can stall a game.
BRAINS = {3: ("house", "heuristic", "heuristic"), 4: ("house", "evolved", "heuristic", "heuristic")}     # by players
SHORTCUTS = (
    ("Space", "Next: on to the rivals' next move"),
    ("Shift+Space", "On to the end of this rival's turn"),
    ("B M F H", "Build, Make (or P), Buy from a factory, harbor"),
    ("S R C L", "Sail, Price, Call the Bank, Load"),
    ("+  -", "Take a loan, repay one"),
    ("E", "End the turn"),
    ("Backspace", "Undo: the last step, or the last move"),
    ("Esc, right mouse button", "One step back, or close a panel"),
    ("Esc or F10", "The menu, when nothing is open"),
    ("Arrows and Enter", "Go along the buttons, press one"),
    ("1 to 9, arrows, Enter", "Choose an option, or type an amount"),
    ("Up Down, Left Right", "An amount: 1 or 5 more or less"),
    ("1 to 9 while buying", "Select a container from the lot of that price"),
    ("1 to 9 while pricing", "Put the container on the lot of that price"),
    ("Arrows, Tab", "The next container, the next place"),
    ("Space, Ctrl+click", "Select this container, or let it go"),
    ("Shift+arrows or click", "Select from here to there"),
    ("Ctrl+Shift+arrows", "Select to the end of the row"),
    ("Ctrl+A", "Select all of them here"),
    ("Enter", "Take what is selected, or finish"),
    ("Delete", "Take a container back out of your bid"),
    ("G", "The game log"),
    ("V", "Look at your card, or cover it (with several players)"),
    ("T", "Talk to a rival, first to one whose offer waits"),
    ("D", "Your deals, and all that was said"),
    ("Y, N, O", "Answer an offer: yes, no, other terms"),
    ("F1", "The rules"),
    ("F11", "Full screen on or off"),
    ("?", "This list"),
)


def deal_companies(rng: random.Random, kept: Mapping[int, C.PlayerColor] = {}) -> list[C.PlayerColor]:
    """All five companies in a random order, the kept ones at their seats. The first ones play. Only looks: `rng`
    is never the game's."""
    free = [colour for colour in C.PLAYER_COLORS if colour not in kept.values()]
    rng.shuffle(free)
    return [kept[seat] if seat in kept else free.pop() for seat in range(len(C.PLAYER_COLORS))]


class Setup:
    """A new game's settings: each choice, and the `GameConfig` they make. `before`: the settings of the
    game before. The bots and companies chosen by hand there stay. The other companies are dealt again, and with them
    who plays how well. After that a seat keeps its bot, whatever is changed at another one."""

    def __init__(self, evolved_available: bool, evolved_note: str, previous: Optional[GameConfig] = None,
                 before: Optional["Setup"] = None):
        HOUSE_BOT.start()
        self.evolved_problem = "" if evolved_available else evolved_note
        previous = previous or GameConfig()
        self.players, self.length, self.human = previous.players, previous.length, previous.human_seat
        mine = previous.human_seat
        self.kept = dict(before.kept) if before is not None else {}
        if mine is not None:
            self.kept[mine] = previous.colors[mine] if previous.colors else C.PLAYER_COLORS[0]
        self.companies = deal_companies(random.Random(), self.kept)
        self.seed = ""
        self.bots: dict[int, str] = dict(before.bots) if before is not None else {      # those chosen by hand
            seat: kind for seat, kind in enumerate(previous.bots) if kind in (*self.kinds, PERSON)}
        self.more = False                         # whether the settings for later are open
        self._cast()

    @property
    def kinds(self) -> list[str]:
        """The bots that can play now. The house bot joins them once it is ready."""
        missing = {"house": not HOUSE_BOT.ready, "evolved": self.evolved_problem}
        return [kind for kind in BOT_KINDS if not missing.get(kind)]

    def _cast(self) -> None:
        """Gives each seat its usual brain: the most cunning character at the table gets the strongest."""
        rivals = [self.companies.index(colour) for colour in PERSONAS if colour in self.companies[:self.players]]
        rivals = [seat for seat in rivals if seat != self.human]
        self.usual = dict(zip(rivals, BRAINS[self.players]))

    def set_company(self, seat: int, colour: C.PlayerColor) -> None:
        """A company chosen by hand. The seat that had it gets this one's."""
        other = self.companies.index(colour)
        if other != seat:
            self.kept.pop(other, None)
        self.companies[other], self.companies[seat] = self.companies[seat], colour
        self.kept[seat] = colour

    def set_human(self, seat: Optional[int]) -> None:
        """You take your company along to another seat."""
        if None not in (seat, self.human):
            self.set_company(seat, self.companies[self.human])
            for held in (self.bots, self.usual):          # the two of you change places
                if seat in held:
                    held[self.human] = held.pop(seat)
        self.human = seat
        self.usual.setdefault(0 if seat is None else seat, "heuristic")

    def set_players(self, count: int) -> None:
        self.players = count
        if self.human is not None:
            self.set_human(min(self.human, count - 1))
        self._cast()

    @property
    def people(self) -> int:
        """How many people play at this screen."""
        return 0 if self.human is None else 1 + sum(self.bots.get(seat) == PERSON for seat in self.others)

    @property
    def others(self) -> list[int]:
        return [seat for seat in range(self.players) if seat != self.human]

    def set_people(self, count: int) -> None:
        if count == 0 or self.human is None:
            self.set_human(0 if count else None)
        while count and self.people != count:
            here = [seat for seat in self.others if self.bots.get(seat) == PERSON]
            if self.people > count:
                del self.bots[here[-1]]
            else:
                self.bots[next(seat for seat in self.others if seat not in here)] = PERSON

    def bot(self, seat: int) -> str:
        usual = self.usual.get(seat, "heuristic")
        usual = usual if usual in self.kinds else "heuristic"
        kind = self.bots.get(seat, usual)
        return usual if kind == PERSON and self.human is None else kind

    def config(self) -> GameConfig:
        return GameConfig(players=self.players, length=self.length, human_seat=self.human,
                          bots=[self.bot(seat) for seat in range(self.players)],
                          seed=int(self.seed) if self.seed else None, colors=tuple(self.companies[:self.players]))

    def rows(self) -> list[Row]:
        def put(name: str) -> Callable:
            return lambda value: setattr(self, name, value)
        w = 106
        kinds = [(kind, BOT_KINDS[kind]) for kind in self.kinds]
        if self.human is not None:
            kinds.append((PERSON, "A person, here"))
        rows: list[Row] = [
            Pick("Players", [(n, str(n)) for n in SEATS], self.players, self.set_players, w),
            Pick("People at this screen", [(1, "1, just me"), *((n, str(n)) for n in range(2, self.players + 1)), (0, "0, watch the bots")],
                 self.people, self.set_people, w)]
        if self.human is not None:
            rows.append(Pick("Your company", [(c, c.value.title()) for c in C.PLAYER_COLORS], self.companies[self.human],
                             lambda colour: self.set_company(self.human, colour), w))
        rows += [Pick("Game length", [(length, length.title()) for length in LENGTHS], self.length, put("length"), w), Words("", gap=-6)]
        person, rival = 1, 0
        for seat in self.others:
            here = self.human is not None and self.bots.get(seat) == PERSON
            person, rival = person + here, rival + (not here)
            free = [c for c in C.PLAYER_COLORS if self.human is None or c is not self.companies[self.human]]
            rows.append(Two(Pick(f"Person {person}" if here else f"Rival {rival}",
                                 [(c, c.value.title() if here else f"{PERSONAS[c].name}, {c.value}") for c in free],
                                 self.companies[seat], lambda colour, seat=seat: self.set_company(seat, colour), w),
                            Pick("", kinds, self.bot(seat), lambda kind, seat=seat: self.bots.__setitem__(seat, kind))))
        if HOUSE_BOT.preparing:
            rows.append(Words("The strongest rival is getting ready, about 20 seconds the first time.", "grey2", gap=3))
        for bot, problem in (("strongest", HOUSE_BOT.problem), ("strong", self.evolved_problem)):
            if problem:
                rows.append(Words(f"The {bot} rival cannot play here ({problem}).", "grey2", gap=3))
        rows.append(Item("Fewer settings" if self.more else "More settings", lambda: put("more")(not self.more)))
        if self.more:
            rows.append(Words("", gap=-7))
            if self.human is not None:
                rows.append(Pick("Your seat", [(k, f"Seat {k + 1}") for k in range(self.players)], self.human, self.set_human, w))
            rows += [Entry("Seed", self.seed, put("seed"), "random", w),
                     Words("The first player is drawn at random. The same seed gives the same game.", "grey2", gap=1)]
        return rows

    def panel(self, start: Callable[[GameConfig], object], cancel: Callable[[], object], leaving: bool = False,
              rules: Callable[[], object] = lambda: None, learn: Optional[Callable[[], object]] = None, new: bool = False) -> Panel:
        """The settings' panel. It closes when a game starts. `leaving`: there is no game to go back to.
        `rules` opens the rules over it, `learn` starts the tutorial, and `new` offers it in a line."""
        def begin() -> None:
            panel.close()
            start(self.config())

        def stop() -> None:
            panel.close()
            cancel()
        offer = [Words("New here? Press L: a short game teaches you how to play.", "yellow"), Words("", gap=-6)] if new and learn else []
        panel = Panel("HARBOR SIM  New game", lambda: offer + self.rows(),
                      [Button("Start", begin, "Enter", go=True), *([Button("Learn to play", learn, "L")] if learn else []),
                       Button("Rules", rules, "F1"),
                       Button("Quit" if leaving else "Cancel", stop, "Esc")],
                      escape=(lambda: None) if leaving else stop, form=True)
        return panel


def confirm_turn(session: GameSession, confirm: Callable, undo_last: Callable, back: Optional[Callable],
                 set_prices: Callable, place: Optional[Callable] = None) -> Panel:
    """The human's turn before it becomes final: its steps, the change in cash, and what to do about it."""
    recap: Recap = session.turn_recap()
    state, me = session.turn.checkpoint, session.human
    colour_of = lambda seat: state.players[seat].color.value  # noqa: E731
    now, then = session.turn.state.players[me].cash, state.players[me].cash
    change = now - then
    rows: list[Row] = [Told(k, step.parts, colour_of, step.seat) for k, step in enumerate(recap.steps, start=1)]
    if not rows:
        rows = [Words("You took no action this turn.", "white")]
    filled = session.filled()
    if filled:
        later = session.turn.applied[-2 if isinstance(session.turn.applied[-1].move, EndTurn) else -1].note[2]
        taken_back = "" if later is not None and later.filled else " Set prices takes back what you did after it."
        rows += [Words(f"The game chose these prices, because you gave none.{taken_back}", "orange", gap=4),
                 Table([[Goods((g.token.color.value,) * g.count), (f"${g.dst.key} in your {STORE[g.dst.kind]}", "white")]
                        for g in filled])]
    said = f"{'+' if change > 0 else '-'}${abs(change)}" if change else "no change"
    rows += [Words("", gap=-5), Table([[("Cash", "grey1"), (f"${then} before", "white"), (f"${now} now", "white"),
                                        (said, "green" if change > 0 else "orange" if change else "grey2")]])]
    rows += [ended(f"You break your promise to {session.companies[fate.other]}: {wording.will(fate.term, session.companies)}.",
                   "orange", BROKEN, gap=3) for fate in session.breaking()]
    rows.append(Words(session.pending_commit[:1].upper() + session.pending_commit[1:] + ".", "grey2", gap=3))
    buttons = [Button("Confirm", confirm, "Enter", go=True), Button("Undo last", undo_last, "Backspace")]
    if back is not None:
        buttons.append(Button("Back", back, "Esc"))
    if filled:
        buttons.append(Button("Set prices", set_prices, "P"))
    title = f"{session.names[me]}, is this right?" if session.shared else "Your turn: is this right?"
    return Panel(title, rows, buttons, escape=back or undo_last, room=270, place=place)


def final_scores(session: GameSession, new_game: Callable[[], object], learn: Callable[[], object]) -> Panel:
    winners = session.winners()
    if session.stalled:
        headline = f"The game stalled and was stopped after {session.config.max_turns} turns. Nobody wins."
    else:
        headline = "Winner: " + " and ".join(session.names[w] for w in winners)
    rows = []
    for seat, (values, card) in enumerate(zip(describe.score_rows(session.scores(), session.names), session.revealed_cards())):
        ink = "yellow" if seat in winners else "white"
        rows.append([*((value, ink) for value in values), Goods(tuple(colour.value for colour in card))])
    def leave_for(command: Callable[[], object]) -> Callable:
        return lambda: (panel.close(), command())
    taught = session.lesson is not None
    words = [f"{name} {kept} of {kept + broken}" for name, (kept, broken) in
             ((name, session.bargains.word(seat)) for seat, name in enumerate(session.companies)) if kept + broken]
    panel = Panel("That was the lesson" if taught else "Final scores", [
        Words(headline, "yellow"), Words("", gap=-6), Table(rows, ("Player", "Cash", "Island", "Left", "Loans", "Total", "Stock", "Card")),
        Words("Total = cash + island + what is left on ship, Bank and harbor - $11 a loan. Ties go to the most factory "
              "stock. A card's colours are worth $10, $10 or 5, $6, $4 and $2.", "grey2", gap=4),
        *([Words(f"Promises kept: {', '.join(words)}.", "grey1", gap=4)] if words else [])],
        lambda: [Button("Play a real game" if taught else "New game", leave_for(new_game), "N", go=True),
                 *([Button("Do it again", leave_for(learn), "D")] if taught else []), Button("Close", panel.close, "Esc")], room=330)
    return panel


def question(text: str, yes: str, then: Callable[[], object], no: str = "Stay") -> Panel:
    """Asks before something is lost. Enter and Esc both mean no, and yes has the key of its first letter."""
    panel = Panel("", [Words(text, "white")],
                  lambda: [Button(no, panel.close, "Enter", go=True), Button(yes, lambda: (panel.close(), then()), yes[0])])
    return panel


def message(title: str, text: str) -> Panel:
    panel = Panel(title, [Words(text, "white")], lambda: [Button("Close", panel.close, "Enter", go=True)])
    return panel


def shortcuts() -> Panel:
    panel = Panel("Keyboard shortcuts", [Table([((keys, "yellow"), (what, "white")) for keys, what in SHORTCUTS])],
                  lambda: [Button("Close", panel.close, "Esc", go=True)])
    return panel
