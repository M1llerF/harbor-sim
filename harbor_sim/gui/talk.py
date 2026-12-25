"""The rivals' speech bubbles, from their ships.

`TalkBubbles` shows what `session.talk` has said since it last looked, in pixel lettering on the table's own
640 x 360 grid. A bubble wears its company's color and emblem, points at its ship, and names the other companies
in their colors. It lies in the strait's passage row, one line high, where no ship ever stays: it covers no ship, crate,
price or money, and nothing a player may choose. Its tail reaches the ship past the others. One conversation at a time: its lines follow one another, each stays only as long as it takes
to read, and all of it goes when the turn (or the delivery) it was about is over. A remark made meanwhile is
left to the log unless it is big news. It only draws: who speaks, and when, is decided in
interact/table_talk.py.

An offer to the person at the controls is a bubble with buttons (and keys). It stands until it is answered, or until
its speaker's turn is over and it has been there for a while. Then it folds up into a mark on the speaker's company
panel, and a click there opens their panel, with the offer and its buttons on top. The game goes on all the time.

A click on any other bubble sends it away, and the next line comes at once. Several people at one screen hear only
what is said during their own turn. The rest waits for them (`Bargaining.tell_news`)."""

from __future__ import annotations

import re
from typing import Optional

import numpy as np

from ..interact.table_talk import BIG, DEALS
from ..parley import Act
from . import lettering
from .geometry import Rect
from .paper import Paper
from .pixels import photo
from .sheet import BUTTON_H, Hot, Sheet, note
from .tools.pixel.art.emblems import COLOURS, EMBLEMS, emblem_map
from .tools.pixel.art.master import MASTER

OFFER_MS = 16000                        # how long an offer stands at least while rivals play on by themselves
OFFER = "offer"                         # its place among the bubbles, beside the seats of those who only talk
AWAY = "Click to send it away."
TIP = "Only talk. Nobody has to keep a word given at this table, and it may be a lie."
SHOW_MS, SHOW_LETTER_MS = 2600, 84      # how long a line stays: a moment, and more for each letter
BEAT_SHARE = 0.6                        # the answer comes after this share of the line before it
ALONE = {"hello"}                       # lines that answer nobody: each waits until the one before is gone
ABOUT_BIDS = {"claim", "out", "pitch"}  # said about a delivery's bids: stale once they are open
WIDTH = 600                             # logical pixels the words may take
CREST = 12                              # the width of the emblem's field at the left of a bubble
SIDES, GAP = (2, 638), 3                # how far the bubbles may spread, and the water between two
ALONG = (0, 4, -4, 8, -8, 12, -12, 16, -16, 19, -19)   # where on a ship's side the tail may end, from its middle
PLATE = {"orange": "orange", "purple": "purple", "teal": "teal", "pink": "pink", "black": "asphalt"}
NAME = {**{colour: f"{colour}_dk" for colour in PLATE}, "black": "red_dk"}
GOODS = {"white": "grey3", "green": "green_dk", "red": "red", "blue": "blue", "yellow": "yellow_dk"}    # inks for their names
INKS = {**{colour.title(): name for colour, name in NAME.items()}, **GOODS, **{colour.title(): ink for colour, ink in GOODS.items()}}
NAMED = re.compile(rf"\b({'|'.join(INKS)})\b")


def reading_ms(text: str) -> int:
    return SHOW_MS + SHOW_LETTER_MS * len(text)


def bubble(name: str, text: str, colour: str, buttons: Optional[Sheet] = None) -> np.ndarray:
    """A bubble's plate at 1x: the company's emblem, then "Name: text" with every company and container colour in its
    own ink, then the `buttons` that answer it."""
    side = buttons.w + 3 if buttons is not None else 0
    room = WIDTH - side - CREST - 10
    said = f"{name}: {text}"
    lines = lettering.fill(said, room) if "\n" in text else lettering.wrap(said, room)
    room = max(map(lettering.width, lines)) + 10
    w = CREST + room + side
    h = max(lettering.LINE * len(lines) + 4, buttons.h + 4 if buttons is not None else 0)
    if buttons is not None and len(lines) == 1:
        text_y = (h - lettering.LINE) // 2 + 1
    else:
        text_y = 3
    a = np.zeros((h, w, 4), np.uint8)
    a[1:-1, :] = a[:, 1:-1] = (*MASTER[PLATE[colour]], 255)
    a[1:-1, 1:CREST] = (*MASTER[COLOURS[colour][0]], 255)
    a[2:-2, CREST:-1] = a[1:-1, CREST:-2] = (*MASTER["white"], 255)
    keys = emblem_map(colour)
    for y, row in enumerate(EMBLEMS[colour], start=(h - 7) // 2):
        for x, key in enumerate(row, start=2):
            if key != ".":
                a[y, x] = (*MASTER[keys[key]], 255)
    for k, words in enumerate(lines):
        x, y = CREST + (5 if "\n" in text else (room - lettering.width(words)) // 2), text_y + k * lettering.LINE
        lettering.stamp(a, words, x, y, MASTER["ink"])
        for named in NAMED.finditer(words):
            before = words[:named.start()]
            lettering.stamp(a, named[0], x + (lettering.width(before) + 1 if before else 0), y,
                            MASTER[INKS[named[0]]])
        if k == 0:
            lettering.stamp(a, words[:len(name) + 1], x, y, MASTER[NAME[colour]])
    if buttons is not None:
        top = (h - buttons.h) // 2
        a[top:top + buttons.h, w - side:w - 3] = buttons.rgba
    return a


def answer_buttons(answers) -> Sheet:
    """The buttons of an offer: a word and its key each."""
    sheet = Sheet(sum(Sheet.button_width(words, key) + 3 for words, key, _ in answers) - 3, BUTTON_H, "white")
    x = 0
    for words, key, _ in answers:
        x = sheet.button(x, 0, words, "on", key, command=key) + 3
    return sheet


class TalkBubbles:
    def __init__(self, app):
        self.app = app
        self.heard = 0
        self.waiting: list = []                  # the running conversation's lines still to come
        self.showing: dict = {}                  # by seat, or OFFER: (speech, after id, its plate, colour)
        self.offer = None                        # the offer on show that waits for the person at the controls
        self.passed = False                      # whether the game has gone on since
        self.seen_turn = 0                       # the turn in which it was shown
        self.ripe: Optional[str] = None          # the timer of its shortest time on show
        self.folded: set[int] = set()            # the numbers of offers that have gone from view
        self.hot: list[Hot] = []                 # its buttons, on the table
        self.body: Optional[Rect] = None
        self.plates: dict = {}                   # where the other bubbles are, by seat
        self.paper = Paper(app)                  # shows what became of a deal
        self.fated = 0                           # how many of them it has shown
        self.stopped = True                      # whether the game has stood still since the last line began
        self.reminded = 0                        # the turn in which you were last told what you had promised
        self.next_line: Optional[str] = None
        self.images: list = []

    def start(self) -> None:
        """A new game: forget the old table's words (the greetings are heard at the first refresh)."""
        self.silence()
        self.forget_offer()
        self.folded = set()
        self.heard = self.fated = self.reminded = 0
        self.paper.clear()

    def listen(self) -> None:
        """Starts the newest conversation, unless one is running that matters as much."""
        session = self.app.session
        self.stopped |= self.app.holding
        self._look_for_offers()
        if session.handing is not None:          # it waits for whoever takes the controls
            return
        self.app.tell_news()
        self.app.ask_quicker()
        self.app.remind()
        fates = session.bargains.fates
        for fate in fates[self.fated:]:
            self.paper.show(fate.doer, fate.other, fate.kind)
        self.fated = len(fates)
        speeches = [speech for _, speech in session.talk.speeches]
        new, self.heard = self._aloud(speeches[self.heard:]), len(speeches)
        delivery = session.committed.delivery
        mine = delivery is not None and delivery.deliverer in session.humans
        if delivery is None or not delivery.waiting and not mine:
            if any(speech.kind in ABOUT_BIDS for speech, *_ in self.showing.values()):
                self.silence()
        if not self.app.talking.get() or self.app.tutorial is not None:           # only what is said to you
            new = [speech for speech in new if self._yours(speech)]
        if not new:
            return
        if mine:                                 # what is said about your own cargo is all there to read, line by line
            self.waiting += new
            if not set(self.showing) - {OFFER}:
                self._speak()
            return
        openers = [k for k, speech in enumerate(new) if speech.beat == 0]
        first = next((k for k in reversed(openers) if new[k].kind in BIG), openers[-1] if openers else 0)
        after = next((k for k in openers if k > first), len(new))
        yours = [k for k in openers if new[k].message is not None and new[k].seat in session.humans]
        if yours:                                # what you say is heard at once, whatever was being said
            first = yours[-1]
            after = next((k for k in openers if k > first), len(new))
        elif (self.showing or self.waiting) and new[first].kind not in BIG:
            return
        if new[first].beat and set(self.showing) == {new[first].to}:      # the answer to what is on show
            self.waiting += new[first:after]
            self._speak()
            return
        self.silence()
        self.waiting = new[first:after]
        self._speak()

    def _yours(self, speech) -> bool:
        return speech.kind in DEALS and speech.to is not None and bool({speech.seat, speech.to} & set(self.app.session.humans))

    def _aloud(self, new: list) -> list:
        """What gets a bubble, in order. An offer to the person at the controls has one of its own."""
        found, session = [], self.app.session
        for speech in new:
            said = speech.message
            if not speech.loud or said is not None and said.act is Act.OFFER and speech.to in session.humans:
                continue
            if said is not None and said.act is Act.ACCEPT and not {said.speaker, said.to} & set(session.humans):
                found.append(session.talk.offer_before(speech))        # two rivals agreed: first what about
            found.append(speech)
        return found

    # --- an offer to you -----------------------------------------------------------------------------
    def _look_for_offers(self) -> None:
        """Shows the offer that waits for the person at the controls, and takes away one that no longer does."""
        app, open_now = self.app, self.app.session.offers()
        if self.offer is not None and self.offer.number not in {offer.number for offer in open_now}:
            self.forget_offer()
        fresh = [offer for offer in open_now if offer.number not in self.folded]
        if app.answers_open:                     # they are all to be seen there
            self.folded |= {offer.number for offer in fresh}
            self.forget_offer()
        elif self.offer is None and fresh:
            self._show_offer(fresh[-1])

    def _show_offer(self, offer) -> None:
        app, session = self.app, self.app.session
        speech = session.talk.speech_of(offer.number)
        self.offer, self.passed, self.seen_turn = offer, False, session.committed.turn
        self.buttons = answer_buttons(app.answers(offer))
        colour = session.committed.players[offer.speaker].color.value
        self.silence()
        terms = "\n".join(app.expected(offer)) or speech.text         # (who does what until when. The log has it in their own words)
        self.showing[OFFER] = speech, None, bubble(self._name(speech), terms, colour, self.buttons), colour
        self.ripe = app.root.after(int(app.pace.get() * OFFER_MS), self._ripen) if app.stepping.get() == "off" else None
        self.place()

    def _ripen(self) -> None:
        self.ripe = None
        self._fold()

    def go_on(self) -> None:
        """The game goes on: remarks are over, and so is an offer whose speaker's turn has passed. What was said about a
        deal of yours in the middle of a turn that is shown as a whole stays until the end of it."""
        if self.stopped or not any(self._yours(speech) for speech, *_ in self.showing.values()):
            self.silence()
        self.passed = True
        self._fold()

    def _fold(self) -> None:
        session = self.app.session
        if self.offer is not None and self.passed and self.ripe is None and session.committed.turn > self.seen_turn:
            who = session.companies[self.offer.speaker]
            self.folded.add(self.offer.number)
            self.forget_offer()
            self.app.place_deal_marks()
            self.app.message(f"You did not answer {who}. You still can: click {who} (T) to see the offer again.")

    def forget_offer(self) -> None:
        if self.ripe is not None:
            self.app.root.after_cancel(self.ripe)
        self.offer = self.ripe = None
        self.showing.pop(OFFER, None)
        self.place()

    def click(self, x: float, y: float) -> bool:
        """A click on the table. True if it was on a bubble, which never means anything else."""
        hot = next((h for h in self.hot if h.rect.contains(x, y)), None)
        if hot is not None:
            self.app.answer(hot.command)
            return True
        seat = next((seat for seat, rect in self.plates.items() if rect.contains(x, y)), None)
        if seat is not None:
            self.dismiss(seat)
        return seat is not None or self.body is not None and self.body.contains(x, y)

    def dismiss(self, seat: int) -> None:
        """Sends a bubble away. The next line comes at once."""
        self._drop(seat)
        if self.next_line is not None:
            self.app.root.after_cancel(self.next_line)
            self.next_line = None
        if self.waiting:
            self._speak()
        self.place()

    def tip(self, x: float, y: float) -> str:
        app = self.app
        if self.body is not None and self.body.contains(x, y):
            return TIP
        if any(rect.contains(x, y) for rect in self.plates.values()):
            return AWAY
        seat = app.partner_at(x, y)
        if seat is None:
            return "Click to see your deals (D)." if app.own_at(x, y) else ""
        return f"Click to talk to {app.session.companies[seat]}, or to see what is known about them (T)."

    # --- the running conversation --------------------------------------------------------------------

    def _speak(self) -> None:
        """The conversation's next line."""
        self.next_line = None
        if not self.waiting:
            return
        speech, self.stopped = self.waiting.pop(0), self.app.holding
        root, session = self.app.root, self.app.session
        self._drop(speech.seat)
        colour = session.committed.players[speech.seat].color.value
        time = reading_ms(speech.text)
        self.showing[speech.seat] = speech, root.after(time, lambda: self._end(speech.seat)), self._plate(speech), colour
        if self.waiting:
            self.next_line = root.after(int(time * self._share(speech, self.waiting[0])), self._speak)
        self.place()

    def _plate(self, speech) -> np.ndarray:
        colour = self.app.session.committed.players[speech.seat].color.value
        return bubble(self._name(speech), speech.text, colour)

    def _name(self, speech) -> str:
        """The characters are the bots'. A person is "You", or their company where several share the screen."""
        session, to = self.app.session, f" to {speech.whom}" if len(speech.heard_by) > 1 else ""
        if speech.seat in session.humans:
            return (session.companies[speech.seat] if session.shared else "You") + to
        return speech.name.split(" (")[0] + to

    def _share(self, speech, answer) -> float:
        """How much of a line's time passes before its answer starts: all of it if there is no room for both."""
        if speech.seat in self.app.session.humans and answer.beat:     # you know what you have said
            return 0
        if speech.kind in ALONE or speech.seat != answer.seat and not self._arranged(
                [(line.seat, self._plate(line)) for line in (speech, answer)]):
            return 1
        return BEAT_SHARE

    def silence(self) -> None:
        """Takes the conversation away: its turn is over, or the menu's switch is off. An offer stays."""
        if self.next_line is not None:
            self.app.root.after_cancel(self.next_line)
        self.next_line, self.waiting = None, []
        for seat in list(self.showing):
            if seat != OFFER:
                self._drop(seat)
        self.place()

    def time_left(self) -> int:
        """Milliseconds until the running conversation has been read."""
        lines = [speech for seat, (speech, *_) in self.showing.items() if seat != OFFER] + self.waiting
        shares = [self._share(*pair) for pair in zip(lines, lines[1:])] + [1]
        return int(sum(reading_ms(line.text) * share for line, share in zip(lines, shares)))

    def _drop(self, seat: int) -> None:
        if seat in self.showing:
            self.app.root.after_cancel(self.showing.pop(seat)[1])

    def _end(self, seat: int) -> None:
        self.showing.pop(seat, None)
        if self.waiting and self.next_line is None and not set(self.showing) - {OFFER}:
            self._speak()
        self.place()

    def _arranged(self, lines: list[tuple[int, np.ndarray]]) -> list[tuple[int, int]]:
        """For each (seat, plate) the plate's left edge and the column of its tail. Empty if they do not all fit
        beside each other with every tail under its own ship."""
        scene, state, keep = self.app.scene, self.app.drawn_state, self.app.renderer.keep
        if scene is None or state is None:
            return [(0, 0)] * len(lines)
        ships = [scene.speech_spot(state, seat) for seat, _ in lines]
        order = sorted(range(len(lines)), key=lambda k: ships[k][0])
        centres = spread([(ships[k][0], lines[k][1].shape[1] / 2) for k in order], *SIDES, GAP)
        found = {}
        for k, x in zip(order, centres):
            h, w = lines[k][1].shape[:2]
            left = round(x - w / 2)
            tails = [round(ships[k][0]) + along for along in ALONG if left + 5 <= ships[k][0] + along <= left + w - 6]
            if not tails or left < SIDES[0]:
                return []
            rows = _tail(_top(scene, h, ships[k][1]), h, round(ships[k][1]))
            found[k] = left, min(tails, key=lambda x: sum(np.count_nonzero(keep[y, x - half - 1:x + half + 2]) for y, half in rows))
        return [found[k] for k in range(len(lines))]

    def place(self) -> None:
        """Draws the bubbles in the passage row, each pointing at its speaker's ship (after every redraw, as
        the renderer clears the table). A ship that sails by passes over them."""
        app = self.app
        canvas, renderer, scene = app.canvas, app.renderer, app.scene
        canvas.delete("talk")
        self.images, self.hot, self.body, self.plates = [], [], None, {}
        if scene is None or app.drawn_state is None:
            return
        names = sorted(self.showing, key=lambda seat: seat == OFFER)
        lines = [(self.showing[name][0].seat, self.showing[name][2]) for name in names]
        while lines and not (spots := self._arranged(lines)):
            lines.pop(0)                         # a ship has moved: the newest line has the room, or an offer
            names.pop(0)
        for name, (seat, plate), (left, x) in zip(names, lines, spots if lines else ()):
            colour = self.showing[name][3]
            side = round(scene.speech_spot(app.drawn_state, seat)[1])
            picture, y = _with_tail(plate, _top(scene, len(plate), side), x - left, side, colour)
            self.images.append(photo(app.root, picture, int(renderer.scale)))
            canvas.create_image(*renderer.to_canvas(left, y), image=self.images[-1], anchor="nw", tags=("talk",))
            h, w = plate.shape[:2]
            top = _top(scene, h, side)
            if name != OFFER:
                self.plates[name] = Rect(left, top, left + w, top + h)
            else:
                edge = left + w - self.buttons.w - 3
                self.body = Rect(left, top, left + w, top + h)
                self.hot = [Hot(hot.name, hot.rect.moved(edge, top + (h - self.buttons.h) // 2), command=hot.command)
                            for hot in self.buttons.hot]
        promised = "" if lines else app.promised_text()
        if promised:                             # nobody talks: the row says what is expected of you
            plate = note(promised, SIDES[1] - SIDES[0] - 10, "asphalt_dk", "white")
            self.images.append(photo(app.root, plate, int(renderer.scale)))
            canvas.create_image(*renderer.to_canvas((sum(SIDES) - plate.shape[1]) // 2, scene.speech_lane[0]), image=self.images[-1], anchor="nw", tags=("talk",))
        moving = [item for motion in app.animator.running for item in motion.items]
        if moving and (lines or promised):
            canvas.tag_lower("talk", moving[0])


def _top(scene, h: int, side: float) -> int:
    """The first row of a bubble in the passage row: at the edge away from the ship, whose side is at a row."""
    first, last = scene.speech_lane
    return last - h if side < first else first


def _tail(top: int, h: int, side: int) -> list[tuple[int, int]]:
    """The rows of a tail from a bubble's edge to a ship's side, with half its width in each."""
    rows = range(top, side, -1) if side < top else range(top + h - 1, side)
    return [(y, round(3 * (1 - k / max(1, len(rows))))) for k, y in enumerate(rows)]


def _with_tail(plate: np.ndarray, top: int, x: int, side: int, colour: str) -> tuple[np.ndarray, int]:
    """The plate and a stepped tail from its column x to the ship's side, as one picture, and its first row."""
    h, w = plate.shape[:2]
    y0, y1 = min(top, side), max(top + h, side)
    a = np.zeros((y1 - y0, w, 4), np.uint8)
    a[top - y0:top - y0 + h] = plate
    for y, half in _tail(top, h, side):
        a[y - y0, x - half - 1:x + half + 2] = (*MASTER[PLATE[colour]], 255)
        a[y - y0, x - half:x + half + 1] = (*MASTER["white"], 255)
    return a, y0


def spread(wanted: list[tuple[float, float]], left: float, right: float, gap: float) -> list[float]:
    """Centres for bubbles (wanted centre, half width), sorted by centre: as near as they can be to where they
    want to be without touching each other or leaving [left, right]."""
    centres, edge = [], left
    for x, half in wanted:
        centres.append(max(x, edge + half))
        edge = centres[-1] + half + gap
    edge = right
    for k in range(len(wanted) - 1, -1, -1):
        centres[k] = min(centres[k], edge - wanted[k][1])
        edge = centres[k] - wanted[k][1] - gap
    return centres
