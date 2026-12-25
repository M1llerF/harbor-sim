# Harbor Sim: how to play

## Starting the window
From the folder that contains `harbor_sim/`:

```
python -m harbor_sim.gui                  # choose the players, then play
python -m harbor_sim.gui --demo           # watch 4 heuristic bots play a whole game
python -m harbor_sim.gui --demo --players 3 --seed 3 --auto-close
python -m harbor_sim.gui --demo --bot house   # watch the house bot play itself
python -m harbor_sim.gui --time night         # always night: cycle (as usual), day or night
python -m harbor_sim.gui --demo --scene robot # one small scene of the harbor again and again
```

`--time` sets the time of day, which the menu can change later. `--scene` takes the name of a scene, in quotes if it has a space ("fish thief", "zapped gull"). A demo then deals the companies that the scene needs. `--help` lists the names and the other options.

The New game panel comes first. Change a line with its arrows (Up, Down, Left and Right on the keyboard) and press **Start**, which Enter does as the panel opens. You pick:
- 3 or 4 **players**,
- how many **people** sit at this screen (see [Several players](#several-players-at-one-computer)). With 0 you watch the bots,
- your **company**, one of five,
- the **game length**: short, standard or extended,
- your **rivals**: who they are, and how well they play. Each new game deals them at random, and the most cunning character at the table plays best (Mr. Crane, or else The Duchess). What you choose by hand stays for the next game, and changing one seat leaves the bots of the others alone.
  - **Strongest**: the house bot. It searches ahead and thinks for about half a second per decision. It is only offered where its engine can be compiled (it needs `g++`) or already has been. Your games against it are recorded in `harbor_sim/runs/ai/human_games/`, with what the bot was thinking, so its play can be reviewed. More than one at a table can stall a game.
  - **Strong**: the simple bot with the parameters found by the strategy search, kept in `harbor_sim/agents/evolved/best_params.json`. To play against the result of a new search, copy its `best_params.json` there.
  - **Good**: the same bot, tuned by hand.
  - **Plays at random**: picks any legal move.
- under **More settings**: your seat, and a seed to replay the same deal (type its digits).

Who goes first is drawn at random.

## New to the game?
Press **L** in the New game panel, or pick **Learn to play** in the menu. It is a short game of a few minutes against two easy rivals, on the real table. A box says one thing at a time: make goods, buy, build, make a deal, sail, bid, sell. It goes on when you did it, and **X** leaves it at any time. At its end you can play a real game, or do it again.

In your first real games, a line and a white frame show the button you need when you hesitate. Each hint goes for good once you know it. **Hints for new players**, in the menu, turns them off, or brings them all back.

**Rules** (or **F1**) explains the game in nine short pages.

The game remembers the hints you know and what you set in the menu. They are kept in `harbor_sim/settings.json` in your Windows application data folder. Delete the file to start afresh.

## The window
The table is pixel art on a 640 x 360 grid, shown full screen at a whole-number scale, so every pixel is a square: 3x on a 1080p screen, 2x at 720p, 4x at 1440p and 6x at 4K. **F11** turns full screen off and on. The first game at a new seating takes a few seconds to prepare the table. Later games start at once.

**The table** is a strait between four company boards. The Off-Shore Bank sits in the middle of the top row and Container Island in the middle of the bottom row. Ships sail and anchor in the strait.
- **Your board** is the one at the bottom left. The opponents follow clockwise in turn order: top left, top right, then bottom right. At 3 players the bottom right is open sea. The top boards are mirrored, so every quay faces the strait. Each board has:
  - the **company panel** at the outer edge: logo, name, cash, loans, and the storage used in the factory and the harbor (for example 3/4). A number in red means full,
  - the **factory track** (left column, with its costs) and the **warehouse track** (right column),
  - the **harbor store**: five lots priced $6 to $2, along the quay,
  - the **factory store**: four lots priced $4 to $1, behind it,
  - four **berths** along the quay, where opponents' ships moor to buy.
- **The Off-Shore Bank** has:
  - the three container lots I, II and III,
  - three cash vaults, each showing the cash on it,
  - one holding bay per company,
  - the bid counter,
  - four berths.
- **Container Island** has four berths and one pad per company. A company's pad holds its **island** containers, which score at the end. When there are more than the pad can show, one container of each colour stands there with its number.
- **Ships at sea** anchor in the strait, each near its own board. A ship never turns: it slides out of its berth to the strait, along it, and into the next berth. A ship anchored in its way moves aside and back.
- **Trays** stand on your road while an action needs them: new containers from Produce, containers you bought and have not priced yet, containers to reshelve or to place in the Bank.
- **During a delivery**, each bidder's road shows **BID** once their sealed bid is in, and an amount such as **BID $5** once the bids are revealed. Your own bid is always shown to you.
- The window title shows the seed, the turn, the moves played, the loan cards and the auction tokens left.

**Rivals play one move at a time.** After each move of a rival, the game waits for you:

- Press **Space**, the yellow **NEXT** button, or click the table for the next move. **Shift+Space** goes to the end of that rival's turn.
- The strip tells the turn in numbered steps, with the new one bright. A turn too long for the strip starts with a button such as **2 earlier**, which opens the log at that turn (or press **G**). The same number stands on the board beside the dotted trail of what moved. The plates by the money show what each company gained or paid. The yellow frame marks whose turn it is.
- When your own turn begins, a band says so. END TURN rests for that moment, so that one click too many on NEXT does no harm.
- **Wait for Next**, in the menu, chooses between a stop after each move, a stop after each turn, or none. With none, each move still stays long enough to read. **Time to read** makes that shorter or longer.

**Your rivals talk.** Each company has a character:
- **Mr. Crane** (black) is quietly ruthless. He keeps his word as long as it pays.
- **The Duchess** (purple) keeps her word, and never forgets who broke theirs.
- **Old Finn** (teal) says little, and the numbers he names are often low.
- **Rosa** (orange) talks big and rarely means it.
- **Pip** (pink) is mostly honest and believes nearly anything.

They also have friends and enemies. The Duchess and Old Finn trust each other, Pip adores Rosa, and The Duchess and Mr. Crane can't stand each other. Friends believe each other sooner and keep their word more often, but nobody takes a bad deal for a friend. You start as a stranger to all of them, and what they think of you depends on how you keep your deals.

They speak in bubbles from their ships, one conversation at a time. A bubble goes once you have had time to read it, or when its turn is over. The LOG keeps every word.
- When they name a sum before a sealed bid, it is sometimes true and sometimes a bluff. Some keep their word far more often than others.
- "I suspect your best colour is red" is a real suspicion, and it can be wrong. The house bot says what it actually believes about the scoring cards. The simpler bots guess from the bids everyone has seen.
- Plain remarks never change how a bot plays. Offers do, see below. Nobody's scoring card is ever given away.
- **Who's who**, in the menu, shows what each rival seems to be up to, how they have been bidding, and whom they like or don't trust. The menu also hides the bubbles.
- To add or change lines, edit the files in `interact/voices/`, then run `python -m harbor_sim.interact.voice_lines` to check them.

**Deals.** You can bargain with your rivals, as at a real table. It is only talk: no deal is binding, nobody pays for breaking one, and a rival may lie to you as you may lie to them.
- **Click a rival's company panel** (or press **T**) for a short list of what you could say to them now, such as "Sell me blue at $1 from your factory". One click, or its number, says it. The **-** and **+** change the price, and a click on a crate with a small arrow changes its colour. You can do this at any time, also in a rival's turn.
- **Your own offer** (**0** in that list) puts anything together: to whom, what they should do, and what you do for it.
  - **To** takes one rival, some of them or everyone. An offer to several counts as one, and each of them answers alone. All the answers come together in one panel, each with its own buttons.
  - Boxes with a tick take several values: red and blue means that either will do, the crate in all colours means any. A boycott can be about several companies: all of them, or just one that the other player picks with their yes. A grey tick at a colour is only a suggestion, and your first choice replaces it.
  - **Name your price** and **you choose** leave a price or a number to them. **Make me an offer** and **let you choose** leave a whole side open: "Do not outbid me. What do you want for it?" They then answer with an offer of their own.
  - **Time**: the next turn, or once it is possible. The lines below your sentence say who does what, from when and until when. (A turn makes only one container of a colour, so three of them have three turns.)
  - **By keyboard** each line is one place, marked with a yellow bar. **Up** and **Down** go from line to line, **Left** and **Right** go from one thing in the line to the next and stop at its ends, **+** and **-** turn its dial, **Space** ticks a box, a letter goes to the word or colour that begins with it (again: to the next one), and a digit sets a number. **Enter** makes the offer. While a panel for talk is open, no key moves anything on the table.
  - A new offer to somebody at this screen who has not answered yet replaces the old one.
- **Behind each company's name** are pages, and **Tab** goes from one to the next. A rival has Talk, Deals and Profile: what they offered, kept and broke, whom they traded with, and what was claimed about them, with what speaks for it and against it. **Your own name** (or **D**) shows your deals: what is still to do, what became of the others, what was turned down, and all that was said. Click a line to see how it came about.
- **An offer to you** is a bubble that says in plain words what you would do, what they would do, and until when. It has buttons: **Yes** (Y), **No** (N) and **Other terms** (O), which opens their offer the other way round for you to change. An offer that leaves something open has **Your offer** (O) instead of Yes. **The game waits for your answer**: until then no rival plays, and your own actions, Undo and NEXT are grey. You can still look at the log, the deals and the rules, or change something in the menu. It also waits while you have a panel for talk open.
- **The small balloon on a rival's company panel** says that you can click it to talk. It is grey, and white while you have a deal with them. A yellow balloon means that an offer of theirs still waits: click the panel to answer it.
- A deal does nothing by itself, each side has to do its part. Who agreed to buy still has to go there and buy. Who agreed to sell at a price still has to move the goods to that price (with **PRICE**, for example) and leave them there until the end of their turn. If you want something from the harbor store of a simple rival who has none, it may say yes and buy it next door, for a price that pays.
- A promise is broken only if it could be kept and was not. If the time ran out, if it was never possible, or if somebody else bought the goods first, nobody broke it. A bid that is sealed already cannot be promised any more. The strongest rival thinks about that too: it weighs whether being quicker than others in a deal of theirs helps it to win, and what they usually do when that happens to them.
- **When somebody else is quicker** and buys what a deal of yours was about, the game asks you what becomes of it. **Keep it** (Enter) gives the buyer one more turn, if the goods are for sale again by then. A simple rival that sold them tries to put them on show once more. **Cancel it** (C) ends the deal, and nobody broke a promise. If you are the one who was quicker, the rival who wanted the goods says that it noticed.
- **Your rivals see what you have done so far in your turn** when you talk to them, also what you could still undo. **A deal makes it final**: once somebody says yes, you cannot undo what you did before, and it does not count against the deal. What you do after it can be undone as always.
- **While it is your turn**, a line in the strait says what others expect of you, and until when.
- Unless you agreed on "once possible", each side has until the end of its next whole turn. If both sides only have to stay away from something, such as the Bank, it counts for both from the moment of the deal. When it is over, the balloon is grey again, whether the deal was kept or not. The LOG tells what became of it, and the rivals remember who kept their word to them.
- What is said stands in the LOG in light blue and in quotation marks. Moves are not in quotation marks: a rival's are grey, yours are orange.
- **Before you break your word** the game tells you. An action that goes against a promise says so while you can still undo it, the panel at the end of your turn names every promise that you break, and Confirm asks once more. Enter goes back, **B** breaks it. A sealed bid asks before it counts.
- Kept and broken promises are counted for everybody. A company's Profile shows them, **Who's who** shows the whole table, and so do the final scores. What you say about your colours is not checked.
- Everybody at the table hears every offer and every deal. If you ask Black to buy nothing from Purple, Purple knows.
- **Offers and deals**, in the menu, turns all of it off.

**The win bar** stands beside your board, as in chess programs. It shows how likely you are to win, and the white line on it is an even share.
- After each of your actions, the plate on top shows what that action changed: **+7** means your chance to win went up by 7 points, **-7** that it went down. Otherwise it shows the chance itself, such as 34%, or dots while it is still thinking.
- An action is compared with what a good player would usually do from the same position. A plain, sensible action is about 0.
- It judges only by what you can know. Rivals' cards are guessed from how they play, and losing to a secret bid is not held against you.
- It appears at once after an action, so you can still undo. Hover over the bar for the exact numbers.
- It is an estimate, not the truth. It uses the engine of the house bot, so it needs the C++ compiler too. **Win bar** in the menu turns it off.

**The control strip** runs along the bottom. From left to right:
- **Turn**: the badge of whose turn it is, the turn number, the three turn steps and your actions left. The steps are 1 pay loan interest, 2 win a Bank auction, 3 take 2 actions. While a rival plays, this shows their colour and turn, and the middle of the strip tells what they do.
- **The actions**: BUILD, MAKE (Produce), BUY-F (Factory Purchase), BUY-H (Harbor Purchase), SAIL, PRICE (Reprice) and BANK (Call Bank).
  - A button is dimmed when its action is not possible now. Hover over it or click it to see why, for example "You have already made goods this turn." The letter on a button is its key.
  - Beside the buttons, the **LOAN**, **REPAY** and **LOAD** chips appear when they can be used.
- **The flow bar** takes the place of the actions while one runs. It shows:
  - the action and its current step,
  - the step's options as buttons. The yellow one is the one that Enter takes. When there are too many, a button such as **All 5** opens a menu of them, and the arrow keys go on to them. An amount has buttons for 1 and 5 less or more around it,
  - for a sealed bid, whose cargo it is and what is in it. If you tied for the top bid, a note says with whom and at how much: that bid stays in, and you add to it or not,
  - **Done**, **Back** and **Cancel**,
  - how many containers are selected and what they cost ("3 selected ($8)").

  A decision you must answer (a delivery bid, accepting a bid...) opens here by itself. Until you have entered something, Cancel and UNDO are grey, for there is nothing to take back.
- **The supply**: containers and factories left per colour, then warehouses and loan cards left. You can drag its pieces onto your board. The game ends when 2 container colours run out. The unused **auction token** rides on the BANK button: drag it onto a Bank lot.
- **Your scoring card**: what each colour on Container Island is worth to you. Opponents' cards stay hidden until the final score table. With several players it lies face down: click it (or press V) to look, and again to cover it.
- **UNDO** and **END TURN**.
- **LOG** (or **G**) opens the game log over the right side of the table: every move in plain English, bots' moves included. The wheel, Page Up and Page Down scroll it. Opponents' delivery bids show as "places a sealed bid" until they are revealed. Its **Close** button, **Esc** or LOG closes it.
- **The menu** (three lines, **F10**, or **Esc** when nothing is open) holds the settings, changed with the arrows beside them:
  - Wait for Next: after each move, after each turn, or never, and the time to read without it,
  - the bot delay: 0 to 2 s per bot move, with each move animated within it,
  - the bots playing or paused,
  - the speech bubbles, offers and deals, and the smoke, trucks and gulls, on or off,
  - the hints for new players,
  - Time of day: Cycle (a day of about ten minutes), Always day or Always night. It is only for show.

  What you set stays for the next start. Below it are New game, Who's who, Learn to play, the rules (also **F1**), the keyboard shortcuts (also **?**) and Quit. Click one or press its number. The menu button closes the menu again. While a game runs, New game, Learn to play, Quit and closing the window ask first, as a game is not saved: Enter stays.

When something is refused, a note above the strip says why, for example "Your harbor store is full (3 of 3)". It goes away after a few seconds.

## Making moves
### Guided actions
Every action follows its steps. The automatic parts happen by themselves: Produce pays the $1 wage and makes the containers. A purchase pays the seller for each container as you take it. You make only the real choices: what to build, where to sail, which seller, which lot, prices, how much to bid. You can never drop a container just anywhere: while you hold a piece, only the places that the current step allows light up.

While an action runs, the places it can use now have a yellow line along their foot and a yellow sign (the price, the amount or the numeral), and the flow bar shows its current step. **Done** finishes a step that places containers: anything still in a tray gets the price you gave last, or, if you gave none, one from the game, and the confirm panel names that one. New goods from Produce need a price, **Done** or **Cancel** before you can end the turn or start anything else. **Back** takes back your last choice or placement within the action. **Cancel** drops the action.

### Buying several containers
A purchase is one action, however many containers you buy, as long as they come from one player and you have room for them. So a purchase stays open: drag a container from the seller to one of your harbor lots, then the next, and the next. The same holds for buying from a harbor onto your ship, and for loading from the Bank.
- A note above the strip says what you bought so far, and BUY-F or BUY-H stays lit. The strip's other buttons work as usual.
- **Start anything else, or end your turn, and the purchase is finished.** Enter, **Done** or a click on the lit button finishes it too.
- **Undo** (or Backspace) gives back the last container you took, then the one before it.
- If you go back to the same seller before doing anything else, it still counts as the same purchase.

### Four ways to act
The strip, the board, drags and the keyboard (next section) all do the same thing: they choose an action and fill in its steps. Mix them freely.
1. **Click the strip.** Click an action button to start that action.
   - BUILD gives a menu of what you can build: each factory colour, and a warehouse, with their costs and the room they add to your stores.
   - The other buttons start their action, and the flow bar asks for its choices: SAIL where to, BUY-F whom to buy from.
   - **Free actions**: LOAN takes a $10 loan and REPAY repays one. When both are possible they share one chip, with a menu. LOAD loads what you won at the Bank when your ship is there.
   - **END TURN** ends your turn.
2. **Click the board.** Click a place on the table for a small menu of what you can do there. If there is only one thing, it starts at once. Examples:
   - your factory track: build each factory colour you can, with its cost. Your warehouse track: build a warehouse,
   - an opponent's factory lots: buy from that player,
   - a dock (an opponent's harbor, a bay of either island) or the open sea: sail there,
   - a Bank lot: call the Bank on it (open it, or outbid),
   - your own lots: Produce, or Reprice that store.

   Inside an action you can also **click to place**: click a container (for sale, in a tray, or on your lots), then click the place where it goes. The places it may go light up while it is selected. Click it again to let go.
3. **Drag pieces**, as at a real table. While you hold a piece, every place that would take it has a yellow line along its foot and a yellow sign, and the one it would land on has a thick yellow frame as well. You need not hit it exactly: a drop just beside it counts. If the drop doesn't fit, the piece slides back and a note says why. A drag can also start an action:
   - your ship onto a dock or the open sea: Sail,
   - a factory or a warehouse from the supply (in the strip) onto your track: Build,
   - an auction token onto a Bank lot: Call Bank on it,
   - a container from an opponent's factory lot straight onto the harbor lot where you want to sell it: buy it. Dropped on your road instead, it waits there for its price,
   - a container from the harbor where your ship lies, or from your place at the Bank, onto your ship: buy or load it,
   - a container of a colour you make, from the supply onto one of your factory lots: Produce,
   - a container between your own lots: Reprice,
   - a container from your own stores onto the Bank's counter or one of its cash lots: a bid for that cash, or a higher bid than the one that leads. On the counter it bids for the lot with the most cash, and a click on another cash lot changes that.

   Loans and money bids move no piece, so they have no drag: click the strip or the Bank lot, or use the keys.

### A bid of containers
The counter shows the containers of your bid with a dashed yellow frame until you make it, and how many lie there of how many it takes to lead, such as 2/3. The plate turns green when it is enough. Until then nothing is final: click a container on the counter, press Delete on it or drag it home to take it back. **Done** or Enter makes the bid.

### Moving several containers at once
Select several containers, then move them all with one gesture. The selected ones have a thick light blue frame, and the flow bar says how many ("3 selected").
- **Click** a container to select it or let it go, one after the other (**Ctrl+click** does the same). **Shift+click** selects everything from the last one you clicked to this one.
- **Draw a box**: press on empty table (not on a piece) and drag. The movable containers inside the box are selected (with Ctrl held, added).
- **Drag** any selected container, and the whole selection goes with it. Or **click a place**, and they all go there.
- A digit prices the containers that have just come onto your road. Once the road is empty, another digit corrects the last one.
- In a picking step (buying, loading, putting containers onto a Bank bid) the selection *is* the pick: **Done** or Enter takes them. A digit is a price here too: **3** selects a container from the $3 lot, **3** again the next one there, and once more, when all of them are selected, lets them go. So **2**, **3**, **3**, **Enter** takes one container for $2 and two for $3. Where there are no prices (your place at the Bank, Container Island), the digits count the containers from the left.
- A group move is one step: **Back** or Backspace takes it all back. If any container of the group can't go (no room, not enough cash), none of them moves, and a note says why.

## The keyboard
You can play a whole game without the mouse. The keys follow the action that is running. **?** lists them.

| Key | What it does |
|---|---|
| **B M F H S R C L** | Start an action: Build, Make (Produce, also **P**), Factory purchase, Harbor purchase, Sail, Reprice, Call Bank, Load from the Bank |
| **E** | End turn (Enter confirms in the panel that follows) |
| **+** / **-** | Take a loan / repay one |
| **1** to **9** | In a list of options: choose that option. When placing on your lots: the **price**, $1 to $4 in the factory, $2 to $6 in the harbor. The selected containers (or the highlighted one) go onto that lot. A price you can't use is refused, with the prices you can use. For an amount (a bid): type it. When picking (buying): select a container from the lot of that **price**. When loading: select the first, second and so on (**0** is the tenth). **Enter** takes the selected ones |
| **Up**, **Down** | In a list: move the highlight. For an amount: one more or less. When placing: the container above or below |
| **Left**, **Right** | When placing: the container beside this one. For an amount: 5 less or more |
| **Arrows** and **Enter** | With no action running: along the buttons of the strip, and press one |
| **Tab** / **Shift+Tab** | Next or previous option, or place |
| **Space** | On a rival's turn: their next move (Shift+Space: to the end of their turn). In your own action: select the highlighted container, or let it go |
| **Shift+arrows** | Select from here to there, as in a spreadsheet. With **Ctrl** as well: to the end of the row |
| **Delete** | Take the highlighted container back out of your bid, or off your ship if it has just come aboard |
| **Ctrl+A** | Select everything in the highlighted place. Press again for everything that can move |
| **Enter** | Choose the highlighted option, set the amount, take the selection in a picking step, or **Done** |
| **V** | Look at your scoring card, or cover it (with several players) |
| **T** | Talk to a rival, first to one whose offer waits, again for the next one. **1** to **9** or **Enter** says a line, **Left** and **Right** change its price, **C** its colour |
| **D** | Your own deals, and all that was said |
| **Tab** in a company's panel | The next page |
| In your own offer | **Up** and **Down** go from line to line, **Left** and **Right** change one. **Space** ticks a box, a letter goes to the choice that begins with it, a digit sets a number. **Enter** makes the offer |
| **Y**, **N**, **O** | Answer an offer: yes, no, or other terms. If you may pick one of several companies, **Y**, **U** and **I** each say yes with one of them |
| **Backspace** | Take back the last choice or placement (a group move counts as one). With no action running, **Undo** |
| **Esc** | One step back and never more: close a panel or the log, else clear the selection, else take back the last step of the action. The **right mouse button** does the same |
| **G** | The game log |
| **F10** | The menu (also **Esc**, when nothing is open) |
| **F1** | The rules: **Left** and **Right** turn the pages, **Esc** closes them |
| **F11** | Full screen off and on |
| **?** | The keyboard shortcuts |

The highlighted container has white brackets round it, a selected one a light blue frame. In a list the highlighted option's places have thick white brackets.

**An example turn.** Produce with three factories, then buy from an opponent:
1. **M**: the new containers wait in the tray. Press **1**, **2**, **3** to put them on your $1, $2 and $3 lots, one by one (or **Ctrl+A**, **2** to put them all at $2). **Enter** finishes.
2. **F**: the list of sellers, where **Enter** chooses the first. **Ctrl+A** twice selects everything they sell ("3 selected ($8)"). **Enter** takes it.
3. The containers wait on your road: press **5**, **5**, **6** to price them, then **Enter**.
4. That was your second action: the confirm panel opens. **Enter** confirms.

A delivery bid takes the amount and two Enters: for example **3**, **Enter** (the bid), **Enter** (seal it). It cannot be taken back, so it never counts before the second one.

### Several players at one computer
Set **People at this screen** in the New game panel. Everyone uses the same screen and takes over when it is their turn.
- A large panel in the company's colour calls the next person, for a turn, an answer or a secret bid. Until they press **Enter** or click it, nothing of theirs is shown and nothing can be done for them. It also tells what the person before them did.
- The control strip always names the company at the controls, and their company panel has a frame.
- The scoring card lies face down in its owner's colour. Click it or press V to look at it. It is covered again as soon as your turn or answer is final.
- The win bar knows your card, so it only shows while the card is open.
- A sealed bid is on the screen while you choose it, so the others have to look away then. Afterwards nobody sees it, not even in the log, until all the bids are opened.
- An offer to somebody else waits quietly until they are at the controls. Whoever takes over reads first what was said to them. What the others said among themselves is behind their own company's name (**D**), with a line where their last turn ended.
- The table stays the way it is, with the first player's board at the bottom left.

### Your turn is undoable until you confirm it
Each action is played as soon as its last step is done, and the table shows it. But nothing is final yet: **Undo** takes back the last step of the running action, or else your latest action exactly, with its log lines. Only a deal with somebody makes what you did before it final.

You confirm your turn in a panel over the table. It lists what you did, step by step, with your cash before and now, and says why it must be confirmed now:
- **End turn** always asks.
- So does the end of your turn after your second action (the turn goes on instead while you could still repay a loan).
- So does any action that hands a decision to another player: a delivery (it starts the bidding), or a Bank outbid that sends someone's containers back.

The panel offers **Confirm** (Enter), **Undo last** (Backspace), which takes back the latest action, and **Back** (Esc). If you left a price to the game, the panel names those containers with their price, and **Set prices** (P) puts them back on your road for you to price. After END TURN, Back simply returns to your turn. Otherwise it reopens the latest action at its last step, so you can change a choice or a placement. The bots wait until you confirm.

Answers to other players' decisions are single actions that open by themselves in the flow bar: a sealed delivery bid (type the amount or use - and +, click the amount to set it, then **Seal it**: the loans it needs are named there, and Back changes it), accepting a bid or buying the cargo out, reshelving outbid containers, placing won containers in the Bank, and seizing. They count as soon as they are complete.

## The rules as implemented
Your aim is the most money at the end. Your total is cash, plus island points, plus leftovers, minus $11 per unpaid loan.

**Start.** Each player has:
- $20,
- one factory of a random colour, with one container on its $2 lot,
- one warehouse,
- a ship at sea,
- a secret scoring card.

The Bank's container lots start with 2, 1 and 0 containers, and its cash lots hold $1, $2 and $3.

**Your turn.**
1. Pay $1 interest for each loan you hold. If you are short of cash, a loan is taken for you if one is available. If you still can't pay, the player on your right seizes containers from you, in this order: island, ship, Bank holding area, harbor store, factory store.
2. If you lead a Bank auction, you win it now. You can't call the Bank on a turn you win an auction.
3. Take 2 actions. Taking a loan ($10, at most 2 loans), repaying a loan ($10) and ending the turn are free. The turn ends by itself after your second action unless you could still repay a loan.

**Actions.** You may take the same action twice, except Produce and calling the Bank, which are once per turn.
- **Build a factory** of a colour you don't have yet. Your 2nd, 3rd and 4th factories cost $6, $9 and $12, and each holds 2 containers.
- **Build a warehouse.** Your 2nd to 5th warehouses cost $4, $5, $6 and $7, and each holds 1 harbor container.
- **Produce.** Pay a $1 wage to the player on your right. Each factory makes one container of its colour, as many as your storage allows. You can't make fewer than that. Then reprice your factory store ($1 to $4).
- **Buy from a factory.** Buy containers from an opponent's factory store at their prices, the money going to them. The containers go into your harbor store, and you reprice it ($2 to $6).
- **Move your ship.** From sea, sail to one of these:
  - an opponent's harbor, where you can buy at once from their harbor store at their prices into your ship (5 spaces),
  - the Offshore Bank, where you can load at once from your Bank holding area,
  - the island, to deliver your cargo. This is not allowed with an empty ship.

  A docked ship can buy or load again as an action, or sail back to sea.
- **Reprice** one of your stores.
- **Call the Bank**, which can't be done once the game end is triggered:
  - open an auction on a container lot (bid cash) or on a cash lot (bid containers from your stores, which are reserved),
  - or outbid the current leader with a bigger bid. The outbid player gets their bid back, and containers are reshelved.

  There is 1 auction token, so only one auction can run at a time. The leader wins at the start of their next turn:
  - a container lot sends its containers to the winner's Bank holding area, and the cash bid goes into the Bank's cash lots,
  - a cash lot pays its cash to the winner, who places the bid containers onto the Bank's container lots.

**Delivery.** When you reach the island, every opponent hands in a sealed bid, paid at once. Bidders may borrow for it.
- If the top bids tie, the tied players bid again in a runoff, adding to their bid.
- You then choose one of two outcomes:
  - **accept** a top bid: that player puts the cargo on their island, and you receive double the bid (the Bank matches it),
  - **buy out**: pay the top bid to the Bank and put the cargo on your own island.
- Every losing bid is refunded.
- Delivering ends your turn.

**Game end.** When 2 container colours are used up in the supply, the game ends after that turn, and any open Bank auctions are won by their leaders. You may not produce in a way that ends the game on a turn when you called the Bank.

**Scoring.**
- **Island.** Your card lists the colours with the values $10, $10/$5, $6, $4 and $2.
  - The second colour is worth $10 only if your island has all five colours, and $5 otherwise.
  - Your most common island colour scores nothing. If several colours tie for most common, the one dropped is the $10/$5 colour if it is among them, otherwise the cheapest of them.
- **Leftovers.** $3 per container on your ship or in your Bank holding area, and $2 per container in your harbor store. Factory stock is worth nothing.
- **Loans.** Each loan still held costs $11.
- **Ties.** The tie-break is the most factory stock.

**Not in the game.** Bluff cards exist but are never used, because sealed bids are simply hidden. The rule questions the rulebook leaves open are answered in `ROADMAP.md`.
