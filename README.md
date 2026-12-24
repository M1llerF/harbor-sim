# Harbor Sim

**Harbor Sim is based on the board game [Container](https://en.wikipedia.org/wiki/Container_(board_game)), designed by Franz-Benno Delonge, Thomas Ewert and Kevin Nesbitt.** It was first published by Valley Games in 2007, then by Mercury Games and now by Allplay. All credit for the game itself goes to them. If you like this, buy the real thing and play it with friends.

This is a free fan project. It is not made, approved or supported by the designers or publishers. The code and the pixel art were made for this project, and the rules are explained in my own words. The five companies, with their names and animals, come from the boards of the Allplay edition. The official rulebook and pictures of the real game are not included.

## Why I made this
I played Container and realized how complex it gets. There are no fixed prices. The players set them all, everyone hides what their containers are worth, and one bad auction can cost you the game. It made me wonder if I could make a bot that plays it well, and does so consistently.

To find out I needed the rules in code, bots to play each other, and a table where I could play against them myself. That table grew into the game you see here.

## The game
You build factories and warehouses, set the prices of your goods, buy from your rivals, sail to Container Island and bid in secret for the cargo that others deliver. Every opponent hides what each container colour is worth to them.

![A table of four players by day](docs/table_day.png)

- 3 or 4 players. You can play with friends at one computer, fill the seats with bots, or watch the bots play.
- New to it? A short game teaches you, one step at a time.
- Play with the mouse (drag or click) or with the keyboard only.
- A hand drawn pixel table with small scenes, a day and a night.
- Rivals with a character of their own. You can bargain with them, make promises and break them, and so can they.
- A win bar like in chess programs, with a + or - for each of your moves.
- Four kinds of bot. The strongest one searches ahead with its own C++ engine.
- The rules engine works without the window, so you can also use it for experiments with your own bots.

![The same table at night](docs/table_night.png)

## Install
You need Windows and Python 3.13 or newer. The window uses tkinter, which comes with the Python installer from python.org.

```
python -m pip install -r requirements.txt
```

This installs numpy and Pillow.

**The house bot needs a C++ compiler.** The strongest bot is compiled on your machine when you open the game for the first time. That takes about 20 seconds in the background, and then the bot can be chosen as the strongest rival in the New game panel. For that `g++` must be on the PATH, for example from [MinGW-w64](https://www.mingw-w64.org). Without it the game works as usual, but the win bar is missing, and so is the house bot from the list of bots. The New game panel says why.

Only Windows is tested. The house bot does not work on other systems, and the arena runs bots there without its sandbox.

## Play
Run this in the folder that holds `harbor_sim/`:

```
python -m harbor_sim.gui           # choose the players, then play
python -m harbor_sim.gui --demo    # watch the bots play a whole game
```

The first start takes a few seconds longer, because the table is drawn once and then kept.

[HOW_TO_PLAY.md](harbor_sim/HOW_TO_PLAY.md) explains the window, the controls and all the rules. If you never played, press **L** in the New game panel for a short game that teaches you. In the game, press **F1** for the rules and **?** for the keys.

## Test
```
python -m pip install -r requirements-dev.txt
python -m pytest harbor_sim/tests
```

Some tests open a window for a moment. Without `g++` the tests of the house bot are skipped, and the summary says so.

## Look inside
| Folder | What it holds |
|---|---|
| `harbor_sim/engine/` | the rules |
| `harbor_sim/agents/` | the simple bots |
| `harbor_sim/ai/` | the house bot, its C++ search engine and its training |
| `harbor_sim/interact/` | guided actions, undo, the turn recap and what the rivals say, without any window |
| `harbor_sim/gui/` | the window and the pixel art |
| `harbor_sim/arena/` | matches between bots under equal limits |
| `harbor_sim/search/` | the search for good bot parameters |

[ROADMAP.md](harbor_sim/ROADMAP.md) has the architecture and the graphics standards for anyone who wants to change something. Training the house bot's network anew also needs PyTorch (`requirements-train.txt`).
