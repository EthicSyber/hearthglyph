# __TITLE__

A visual novel, made with [hearthglyph](https://github.com/EthicSyber/hearthglyph).

```sh
pip install -r requirements.txt
python game.py                  # read it
python game.py --edit           # write it, in the story editor
python game.py --check          # what's wrong with it, if anything
pytest                          # the tests
```

## Reading

enter goes on; the arrows and enter choose. `b` reads back what's gone, `a` reads on by itself,
tab skips to the next choice, `h` hides the words to see the picture, `s` saves and `l` loads,
and `m` changes how the pictures are drawn (try it if a terminal draws thin lines through them).
The endings you've found are kept.

## Writing

The story is `story.story`, a plain text file. The top says who's in it:

```
title: __TITLE__
start: storm
cast wren = Wren, #8ad0ff, child      # key = name, colour of their name, voice
```

Then come the scenes, each starting `== name`:

```
== storm
bg shore                              # the background
show wren left                        # who's on stage, and where (left, centre, right)
wren: There's a ship out there!       # someone speaking
wren (glad): We did it!               # ...in a mood (their portrait for that mood)
The storm came in off the sea.        # any other line is told
? What does Wren do?                  # a choice: the question...
* Stay -> wait                        # ...and each answer, and the scene it goes to
* Follow her -> climb {set brave}     # an answer can set a flag
if brave -> brave_idea                # jump when a flag is set (or: if courage >= 2)
-> lit                                # jump on
end keeper The new keeper             # an ending: its name and title
```

There's more: `music NAME`, `sound NAME`, `hide NAME`, `wait 1.5`, `shake`, `flash #fff0c0`,
`set flag = 3`, `set flag += 1`, `clear flag`, and `{flag}` in a line shows its value.

`python game.py --edit` opens the story editor: the text beside a map of every scene and where it
goes, with the endings each scene can still reach, and mistakes listed as you type (`ctrl+g` goes
to one). `ctrl+t` plays the story from the start and `ctrl+p` from the scene you're in; esc comes
back to the text, and `ctrl+s` keeps it.

## Drawing

- **Portraits** are sprites in `portraits/`: `wren.json` is how Wren looks in any mood and
  `wren-glad.json` when she's glad. Draw them, or a new person, in the sprite editor:
  `hearthglyph spriteedit portraits/wren.json`. A sprite with several frames plays them in turn
  (Wren blinks). Someone without a portrait is drawn as a plain shape in their colour.
- **Backgrounds** are functions in `backgrounds.py`, drawn fresh every frame so things can move
  (the lighthouse beam, the rain). Add one to `BACKGROUNDS` and `bg its-name` shows it.

The game is `game.py`, using the engine's public API: `hearthglyph.engine.novel` reads and shows
the story and `hearthglyph.engine.storyedit` is the editor. The tests in `test_game.py` check the
story reads cleanly and every ending can be reached, everything it names is drawn, and it plays
to an ending.
