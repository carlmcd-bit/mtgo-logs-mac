# MTGO Replay for Mac

For every Magic Online game, writes an **action-by-action** log with the board state after each
action: permanents (with counters and attackers), graveyards, exile, life totals, hand/library
counts, known cards in hand and the stack. A web viewer lets you step through each game.

This is a macOS fork of [SrLluvia/mtgo-logs](https://github.com/SrLluvia/mtgo-logs), which is
made for Windows. It adds a menu bar app and finds MTGO inside the Wine wrapper it runs in on a Mac
(for example MTGO-Mac or CrossOver). For the Windows
installer, use the original project.

## Install (no Python needed)

1. Download `MTGO-Replay-mac-<version>.zip` from the
   [Releases page](https://github.com/carlmcd-bit/mtgo-logs-mac/releases) (under *Assets*).
2. Double-click it to unzip, then drag **MTGO Replay** into your Applications folder.
3. Open it. The app isn't signed yet, so the first time macOS blocks it: click *Done*, open
   *System Settings → Privacy & Security*, scroll down and click *Open Anyway*.
4. An icon appears in the menu bar (no window and no Dock icon). Allow access to Documents if asked.

Needs a Mac with Apple silicon (M1 or newer) and MTGO running under Wine.

**Open the app before MTGO** so it can save `mtgo.log`, which MTGO erases every time it starts. The app
does not start at login by itself; to have it do so, add it in *System Settings → General → Login Items*.

### The menu bar app

The menu shows whether the app is watching and the last review it wrote, and has:

* *Open Viewer*: the web viewer in your browser (see [Web viewer](#web-viewer)).
* *Open Reviews Folder*: reviews are saved in `~/Documents/MTGO Replay`.
* *Set Output Directory…*: save reviews somewhere else. The choice is remembered, and the app offers
  to move your existing reviews there.
* *Show Activity Log*, *Pause/Resume Watching* and *Quit*.

Data and caches (notes, card database, saved `mtgo.log` snapshots) live in
`~/Library/Application Support/MTGO Replay`.

MTGO's folders and your player name are detected automatically. If reviews mix you up with your
opponent, quit the app and run it once from Terminal with your MTGO name:

```
"/Applications/MTGO Replay.app/Contents/MacOS/MTGO Replay" --me YOUR_NAME
```

(or set the `MTGO_PLAYER` environment variable).

## Usage from source

Needs Python 3.10+ (no dependencies; the menu bar app also needs `pip install rumps`). From a
Terminal in this folder:

```
python3 -m mtgo_replay                 # the 10 most recent matches
python3 -m mtgo_replay --last 25       # the 25 most recent
python3 -m mtgo_replay --match 78a8    # only the match whose id starts with 78a8
python3 -m mtgo_replay --archive-only  # only save the mtgo.log snapshots (see below)
python3 -m mtgo_replay --watch         # automatic mode (see below)
python3 -m mtgo_replay --serve         # the web viewer
python3 -m mtgo_replay --menubar       # the menu bar app
```

### Where MTGO is found

MTGO's folders are found by searching the MTGO-Mac and CrossOver prefixes and `~/.wine*` for
`drive_c/users/*/AppData/Local/Apps/2.0`, whatever the prefix and user are called. If several are
found, all are scanned, most recently played first. If yours is somewhere else:

* `--wine-prefix PATH` (or `MTGO_WINE_PREFIX`): the prefix that holds `drive_c`, or a folder of
  prefixes. Repeat the option for several.
* `--apps-root PATH` (or `MTGO_APPS_ROOT`): MTGO's `Apps/2.0` folder itself.

### Output and data folders

`--out` / `--data`, or `MTGO_REPLAY_OUT` / `MTGO_REPLAY_DATA`. From a source checkout they default to
`output/` and `data/` in this folder; the app uses `~/Documents/MTGO Replay` and
`~/Library/Application Support/MTGO Replay`. A folder chosen with the app's *Set Output Directory…*
is used by the command line too, unless `--out` or `MTGO_REPLAY_OUT` say otherwise.

## Automatic mode

This is what the menu bar app runs. From source: `python3 -m mtgo_replay --watch`. Every 30 s it:

* saves the `mtgo.log` snapshots before MTGO erases them,
* looks for new or changed matches (including new folders MTGO creates when it updates),
* once a match is over ("wins the match", or 10 minutes without changes if someone disconnects),
  writes its reviews to the output folder.

On its first start it marks the existing history as already seen and only processes what is played
afterwards. Only one copy can run at a time. Activity log: `watch.log` in the data folder. After an
update, reviews written by an older version are regenerated when it starts, so old matches get the
improvements too. Options: `--interval 30` (seconds between checks), `--idle 10` (minutes).

## Web viewer

*Open Viewer* in the menu bar app, or `python3 -m mtgo_replay --serve` from source. It opens `http://127.0.0.1:8765/` in your browser with every generated match:

* the board after each action (opponent on top, you at the bottom): creatures/other permanents and
  lands (grouped), counters, P/T, attackers, known hand, graveyard / exile / known-library piles
  (click to see them all) and the stack; cards that just arrived in a zone are highlighted,
  estimates are outlined with `⚠`,
* card images from Scryfall (resolved once and cached in `scryfall.json` in the data folder; hover a card for a
  large preview and its notes; without internet cards are shown as text),
* navigation: `←`/`→` previous/next action, `↑`/`↓` previous/next turn, `Home`/`End`, a timeline with
  turn marks, and a clickable log. The URL keeps the current position, so it can be bookmarked.

* **Tags and review notes** per match, saved in `notes.json` in the data folder (kept when reviews are regenerated):
  * *my deck*: which of your saved decks you played. Detected automatically: identical to the exact
    list MTGO saved for the game when available, otherwise the saved version that contains every card
    you played (ties go to the one saved last before the match). Pick another one to correct it;
  * *vs deck*: the opponent's deck (suggests the names you already used), shown in the match list;
  * *Review notes*: press `N` (or use the box above the log) to pin a note to the current game and
    action ("should I have held Force here?"). Notes appear on the timeline and in the log, jump to
    their position when clicked, and can be ticked as reviewed;
  * *Show*: filter the match list by opponent deck, matches with notes to review, or untagged ones.

Options: `--port 8765`, `--no-browser`.

## Output

`<output folder>/<date>_vs_<opponent>/gameN.txt` and `gameN.json` (one file per game of the match).

* `.txt`: for reading. Each log line followed by the resulting state.
* `.json`: the same data, structured (meant for a frontend).

About hidden information:

* **Your hand.** The game log never names what anyone draws. With `mtgo.log` snapshots (see below)
  your hand is exact at every action (~99 % of states). Without them, every card you later cast,
  play, discard or exile from hand is shown from the moment it was *certainly* in your hand
  (dated by its object id, or the latest draw it can have come from); the rest is "unknown".
* **Tapped permanents.** Neither the log nor the snapshots record tapping. Certain: attackers (unless
  vigilance), `{T}` ability costs, lands that enter tapped, "tap/untap target" effects and the untap
  step. Estimated (`tapped?` / ⚠ in the viewer): lands and other sources tapped to pay each spell or
  ability. The cost comes from how the log says it was cast (normal, warp, flashback, escape, evoke,
  kicker, X, delve) and the sources are chosen by the colors they make. Phyrexian mana is assumed
  paid with life, and cost reducers or rituals aren't modelled.
* **Equipment, auras and P/T.** Equip activations, optional attaches (Cori-Steel Cutter), auras and
  "attach this Equipment to it" effects attach the card to its creature (drawn behind it in the
  viewer). The P/T shown includes counters, equipment/aura bonuses, anthems and "until end of turn"
  effects (prowess, pump spells, "this creature gets +2/+0"); modified values are coloured and the
  hover preview lists every modifier.
* **Library.** Only cards whose position is known are shown: put on top by an effect (in order)
  or sent to the bottom (e.g. Atraxa). A shuffle forgets them. Scry/surveil don't name the cards.

Legend used in the `.txt`:

| Mark         | Meaning |
|--------------|---------|
| `(inferred)` | Not in the log, but follows from the rules (e.g. Fatal Push resolved → creature destroyed). |
| `⚠`          | Estimate or guess (combat damage, which creature was sacrificed, late corrections). |
| `≈`          | Approximate value (life after combat or shocklands; opponent's library shown as `~`). |
| `[exact]`    | State copied from MTGO's own exact snapshot (see below). |

## Where the data comes from

1. **`Match_GameLog_*.dat`** (always available): MTGO's event log. It does not say what you draw,
   when a spell resolves, when a creature dies, which land a fetchland found, or life totals.
   The program reconstructs them:
   * stack resolution inferred from what happens next,
   * spell/ability effects from their oracle text (destroy, exile, bounce, damage, wipes, edicts, searches…),
   * combat damage estimated from power/toughness and counters,
   * MTGO gives each card a new, increasing object id every time it changes zone: when a card later
     shows up with an "unexpected" id, past states are corrected (e.g. which land a fetchland found).
2. **MTGO's card database** (`CardDataSource`, offline): names, types, P/T, loyalty and oracle text,
   keyed by the same ids the game uses. Cached in `cards.json` in the data folder.
3. **Your saved decks** (`grouping *.xml`): to name the deck you played in each match (MTGO never
   logs deck names, only the exact card list when snapshots are available).
4. **`mtgo.log`** (optional but very valuable): MTGO writes exact state snapshots there (life,
   your hand, every zone) plus your exact decklist. **MTGO erases this file every time it starts**,
   so the program archives it to `clientlogs/` in the data folder whenever it runs. Games with archived
   snapshots are much more accurate (exact life and hand).
   → Keep the app running (or run `--archive-only` / `--watch`) **before reopening MTGO**
   so they are not lost.

## Accuracy (measured against MTGO's exact snapshots, 5 games)

From the `.dat` alone: library count 97 %, hand count 88 %, public zones identical in 80 % of the
states (0.5 cards off on average). Life is the hardest part (fetched shocklands that are never
named, exact timing of combat damage): exact in ~34 % of the states, hence the `≈` mark.
With `mtgo.log` snapshots the values become exact.

## Development

```
python3 -m unittest discover -s tests
```

The tests use synthetic logs and a tiny card database (no MTGO or personal data needed) and run on
every pull request (GitHub Actions, macOS and Windows, Python 3.10 and 3.14).

The engine is split by responsibility: `engine.py` (event handlers) combines `identity.py`
(object identity and zone changes), `stack.py` (when things resolve), `effects.py` (oracle effects,
P/T, attachments), `combat.py`, `payments.py` (mana and tapped lands) and `hands.py` (the player's
hand), over the data classes in `model.py`.

## Building the app

```
sh build_mac_app.sh
```

Needs Python 3.11+ (python.org or Homebrew). The build tools are installed into `.venv-build`. The
result is `build/dist/MTGO Replay.app` and `build/dist/MTGO-Replay-mac-<version>.zip` (version from
`mtgo_replay/__init__.py`). The build is for Apple silicon.

GitHub Actions (`mac-app` workflow) builds and launch-tests the app on every pull request. When a
change that bumps the version in `mtgo_replay/__init__.py` reaches `main`, it publishes the zip as a
new release named `mac-v<version>`.

## Code layout

```
mtgo_replay/
  paths.py      locate MTGO's folders (Wine prefixes on macOS)
  gamelog.py    read the binary .dat files and split a match into games
  events.py     turn each log line into a structured event
  carddb.py     MTGO's offline card database
  engine.py     game-state reconstruction engine (event handlers)
  model.py      its data classes; identity.py, stack.py, effects.py, combat.py,
                payments.py and hands.py hold the rest of the engine
  clientlog.py  archive/read mtgo.log (exact snapshots and decklists)
  snapshots.py  merge exact snapshots into the reconstruction
  decks.py      saved decks and guessing the deck used
  pipeline.py   process one match into per-game files
  watch.py      automatic mode (--watch)
  render.py     write the .txt and .json files
  server.py     local web server for the viewer (--serve)
  macapp.py     the macOS menu bar app (--menubar)
  launcher.py   the packaged app's entry points
  viewer/       the web viewer (plain HTML/CSS/JS, no build step)
```

The Windows files from the original project (`*.bat`, `watch_mtgo.pyw`, `build_installer.ps1`,
`installer/mtgo-replay.iss`) are still here and still work on Windows; see
[the original README](https://github.com/SrLluvia/mtgo-logs#readme) for them.

## License

[MIT](LICENSE): anyone may use, copy, modify and distribute this code freely, as long as the
copyright notice is kept. Original work © SrLluvia; see [LICENSE](LICENSE).
