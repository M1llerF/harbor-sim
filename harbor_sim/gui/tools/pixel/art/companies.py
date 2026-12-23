"""How each company's place looks: its name, warehouse style, roof, ground, roads, floors and smoke."""

THEMES = {
    "orange": dict(name="UNITED MISCELLANY", warehouse="gable", roof=("orange", "orange_dk", "sand_lt"), wall="sand",
                   ground=("sand", "sand_dk", "sand_lt", 18, 10, 0.18), apron="planks", edge="timber",
                   road=("asphalt", "white"), floor="grey1", paint="orange", accent="white", court="grey1",
                   smoke="grey1"),
    "purple": dict(name="KRAKEN GLOBAL", warehouse="glass", roof=("purple", "purple_dk", "grey1"), wall="grey1",
                   ground=("steel", "steel_dk", "steel", 44, 26, 0.0), apron="concrete", edge="cope",
                   road=("asphalt_dk", "white"), floor="asphalt", paint="white", accent="purple", court="steel_dk",
                   smoke="grey1"),
    "teal": dict(name="PORT N STUFF", warehouse="vault", roof=("teal", "teal_dk", "shallow_lt"), wall="wood_lt",
                 ground=("grey2", "grey3", "grey1", 12, 8, 0.22), apron="planks", edge="timber",
                 road=("asphalt", "sand_lt"), floor="planks", paint="teal", accent="white", court="grey2",
                 smoke="grey1"),
    "pink": dict(name="SAINT KRILL", warehouse="hub", roof=("pink", "pink_dk", "white"), wall="white",
                 ground=("white", "grey1", "white", 52, 40, 0.0), apron="concrete", edge="cope",
                 road=("asphalt", "pink"), floor="grey1", paint="pink", accent="white", court="grey2",
                 smoke="white"),
    "black": dict(name="BLACKREEF", warehouse="bunker", roof=("asphalt", "asphalt_dk", "red"), wall="steel_dk",
                  ground=("asphalt", "asphalt_dk", "steel_dk", 30, 20, 0.12), apron="steel", edge="rocks",
                  road=("asphalt_dk", "red"), floor="steel_dk", paint="red", accent="yellow", court="asphalt_dk",
                  smoke="asphalt"),
}
