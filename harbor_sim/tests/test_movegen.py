import random
from collections import Counter
from itertools import product

from harbor_sim import components as C
from harbor_sim.containers import Lots
from harbor_sim.movegen import SimplePricing
from harbor_sim.state import District


# The references are the implementations from before Phase 1's speed-up.
def reference_layouts(contents: Counter, prices: tuple[int, ...]) -> list[Lots]:
    colors = [c for c in sorted(contents) if contents[c] > 0]
    if len(colors) <= 2:
        choices = product(prices, repeat=len(colors))
    else:
        choices = ((price,) * len(colors) for price in prices)
    return [Lots.of(_group(colors, chosen, contents)) for chosen in choices]


def _group(colors, chosen, contents) -> dict[int, Counter]:
    lots: dict[int, Counter] = {}
    for color, price in zip(colors, chosen):
        lots.setdefault(price, Counter())[color] = contents[color]
    return lots


def reference_purchases(district: District, budget: int, room: int) -> list[Lots]:
    units = [(price, color) for price in sorted(district.lots)
             for color in sorted(district.lots[price]) for _ in range(district.lots[price][color])]
    runs = [units] + [[u for u in units if u[1] is color] for color in C.COLORS]
    found = []
    for run in runs:
        for size in range(1, min(room, len(run)) + 1):
            bought = Lots.of(_units_to_lots(run[:size]))
            if bought.cost() <= budget:
                found.append(bought)
    return list(dict.fromkeys(found))


def _units_to_lots(units) -> dict[int, Counter]:
    lots: dict[int, Counter] = {}
    for price, color in units:
        lots.setdefault(price, Counter())[color] += 1
    return lots


def random_district(rng: random.Random, prices: tuple[int, ...]) -> District:
    district = District.empty(prices)
    for _ in range(rng.randrange(9)):
        district.lots[rng.choice(prices)][rng.choice(C.COLORS)] += 1
    return district


def test_layouts_match_the_reference():
    rng = random.Random(1)
    pricing = SimplePricing()
    for _ in range(500):
        prices = rng.choice((C.FACTORY_LOT_PRICES, C.HARBOR_LOT_PRICES))
        contents = random_district(rng, prices).contents()
        assert list(pricing.layouts(contents, prices)) == reference_layouts(contents, prices)


def test_purchases_match_the_reference_without_repeats():
    rng = random.Random(2)
    pricing = SimplePricing()
    for _ in range(500):
        district = random_district(rng, C.FACTORY_LOT_PRICES)
        budget, room = rng.randrange(25), rng.randrange(-1, 7)
        assert list(pricing.purchases(district, budget, room)) == reference_purchases(district, budget, room)


def test_color_hash_agrees_with_equality():
    assert C.Color.RED == "red"
    assert hash(C.Color.RED) == hash("red")
