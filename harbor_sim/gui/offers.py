"""What a button of the control strip offers: its action's entries in the catalog, and their menu lines."""

from __future__ import annotations

from .. import components as C
from ..interact import reasons
from ..interact.catalog import ActionCatalog, Availability, Entry
from ..interact.flow_run import CardAction
from . import room

LISTED = {CardAction.BUILD}      # buttons that list their action's first choices at once: each factory colour, a warehouse


def offered(catalog: ActionCatalog, action: CardAction) -> list[Entry]:
    entries = [entry for entry in catalog.entries() if entry.action is action]
    if action not in LISTED:
        return entries
    return [choice for entry in entries for choice in catalog.choices(entry) if choice.prefill]


def availability(catalog: ActionCatalog, action: CardAction) -> Availability:
    """Whether a button can be used, else why not."""
    found = catalog.by_action()[action]
    if found.available and action in LISTED and not offered(catalog, action):
        return Availability(False, reasons.action(catalog.view.state, catalog.me, action.value))
    return found


def menu_label(entry: Entry) -> str:
    """An entry as a menu line, with its cost where the label does not say it."""
    building = dict(entry.prefill).get("build")
    if building is not None:
        return f"{entry.label}  {room.adds(building)}"
    extra = {CardAction.PRODUCE: f" (pay the ${C.UNION_WAGE} wage)"}.get(entry.action, "")
    return entry.label + (extra if "$" not in entry.label else "")
