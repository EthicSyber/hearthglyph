# __TITLE__

A real-time strategy game, made with [hearthglyph](https://github.com/EthicSyber/hearthglyph)'s
strategy engine.

```sh
pip install -r requirements.txt
python game.py                          # the menu: a skirmish, the missions, the editors
python game.py --map 2 --level 3        # a skirmish on the second map, against level 3
python game.py --mission 1              # the first mission
python game.py --edit                   # the map editor
python game.py --units                  # the unit editor
pytest                                  # the tests
```

## Playing

Click a unit to choose it, drag a box round several, and right-click to send them: on an enemy
they attack it, on ore your harvesters dig it, anywhere else they go there. The sidebar shows your
money and power, the minimap and what the chosen building makes: click to make one, and click a
building that's ready to put it down. `a` attack-moves, `p` patrols, `g` guards, `h` holds and `s`
stops; `1` to `9` choose a control group, and `c` then a number makes one. `=` and `-` zoom in to
the pixel sprites and back out, `n` turns the sounds off and on, space pauses, and Esc leaves. You
win a skirmish when their last building falls; a mission has its own objectives, down the sidebar.

## Making it yours

- **The maps** are the `.json` files in `maps/`. The map editor (`python game.py --edit
  maps/2-ridges.json`) paints the ground, puts down each side's start, and mirrors one half onto
  the other to make it fair; `g` plays it with this game's rules. A new map is a new file in `maps/`.
- **The rules** are `rules.json`: every kind of unit and building, the weapons against each
  armour, the ground and the resources. The mortar is this game's own, made at the factory.
  `python game.py --units` edits them and works out who beats whom; `g` tries a unit in a fight.
- **The missions** are in `missions/`: a map, a briefing, objectives (destroy, protect, survive,
  reach, gather, build, hold) and triggers (when something happens, say something, send units,
  give money, win or lose). They're plain JSON, played by this game's rules.
- **The computer** plays at levels 1 to 5. A mission says which sides it plays, and how well.

The engine's guide is [docs/ENGINE.md](https://github.com/EthicSyber/hearthglyph/blob/main/docs/ENGINE.md),
and its part on strategy starts at "Real-time strategy".
