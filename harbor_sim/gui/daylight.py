"""Turns the pixel table from one look to the next (day, dusk, night, dawn).

The next look is made ahead of time, a few pictures at a time between other work. Then every picture on the table
changes at once, without drawing the table again, so nothing that moves has to stop."""

from __future__ import annotations

import time
from typing import Callable, Iterator, Optional

SLICE_MS = 12          # work done at one go while the next look is made
PAUSE_MS = 30          # and the rest between
NEXT = "next-look"     # the hidden items that hold the next look's pictures


class Daylight:
    def __init__(self, app):
        self.app = app
        self.after_id: Optional[str] = None
        self.look = "day"                       # what the table shows, or will show in a moment
        self.done: Optional[Callable[[], None]] = None
        self.ready: Callable[[], bool] = lambda: True

    def turn_to(self, look: str, done: Optional[Callable[[], None]] = None, ready: Callable[[], bool] = lambda: True) -> None:
        """Changes to a look once its pictures are made and `ready` says yes, then calls `done`."""
        self.stop()
        self.look, self.done, self.ready = look, done, ready
        if hasattr(self.app.scene, "dressed"):  # (the photo table has no looks)
            self._step(self._made(), self._table())

    def stop(self) -> None:
        if self.after_id is not None:
            self.app.root.after_cancel(self.after_id)
            self.after_id = None
            self.app.renderer.canvas.delete(NEXT)

    def _table(self) -> tuple:
        renderer = self.app.renderer
        return self.app.scene, renderer.images, renderer.scale

    def _step(self, work: Iterator, table: tuple) -> None:
        self.after_id = None
        if table != self._table():              # another game or another size has its own pictures to make
            self.app.renderer.canvas.delete(NEXT)
            self.turn_to(self.look, self.done, self.ready)
            return
        end = time.perf_counter() + SLICE_MS / 1000
        for rest in work:
            if rest or time.perf_counter() >= end:
                self.after_id = self.app.root.after(PAUSE_MS, self._step, work, table)
                return

    def _made(self) -> Iterator[bool]:
        """Makes the look's pictures and puts them on the table, a small piece of work at each step. It yields True
        when it has nothing to do but wait."""
        scene, images, _ = self._table()
        renderer, look, assets, photos = self.app.renderer, self.look, {}, {}
        while (missing := [name for name in scene.pictures if name not in photos]) or not self.ready():   # play may add more meanwhile
            if not missing:
                yield True
            for name in missing:
                assets[name] = scene.dressed(name, look)
                yield False
                photos[name] = images.photo(assets[name])
                yield False
                renderer.canvas.create_image(0, 0, image=photos[name], state="hidden", tags=(NEXT,))   # Tk converts it now
                yield False
        scene.look = look
        scene.assets.update(assets)
        images.cache.update(photos)
        for sprite, items in zip(renderer.sprites, renderer.items):
            if sprite.asset in photos and items:
                renderer.canvas.itemconfigure(items[0], image=photos[sprite.asset])
        renderer.canvas.delete(NEXT)
        if self.done:
            self.done()
