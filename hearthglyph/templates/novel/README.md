# __TITLE__

A visual novel, made with [hearthglyph](https://github.com/EthicSyber/hearthglyph).

```sh
pip install -r requirements.txt
python game.py                  # read it
python game.py --edit           # write it, in the story editor
python game.py --lang es        # read it in Spanish
python game.py --check          # what's wrong with it (and its translations), if anything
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

## Other languages

`story.es.story` is the story in Spanish. It lists every line a reader sees (the title, the
names, the narration, what each person says, the questions, the choices and the endings), each
followed by `= ` and the same line in Spanish:

```
== storm
wren: Ada! There's a ship out there. I saw its light, past the rocks!
= ¡Ada! Hay un barco ahí fuera. ¡He visto su luz, más allá de las rocas!
? What does Wren do?
= ¿Qué hace Wren?
```

A person writes the translations; the reader only swaps each line for its translation, so the
scenes, choices and endings stay the same and a save works in either language. A line left as a
bare `=` shows as written; the title is the same in both, until you give the Spanish its own.

- `python game.py --lang es` reads it in Spanish.
- `python game.py --edit es` opens the translation in the story editor, with how many lines each
  scene has left to translate on the side; `ctrl+g` goes to the next one, `ctrl+t` plays it.
- For another language, `python game.py --edit fr` starts `story.fr.story` with every line ready
  to fill in. When you change the story, `hearthglyph translate story.story es` brings a
  translation up to date: what's done is kept, and new or changed lines come back to translate.

The Spanish is a draft, to show how it's done: have a Spanish speaker read it before you share it.

## Drawing

- **Portraits** are sprites in `portraits/`: `wren.json` is how Wren looks in any mood and
  `wren-glad.json` when she's glad. Draw them, or a new person, in the sprite editor:
  `hearthglyph spriteedit portraits/wren.json`. A sprite with several frames plays them in turn
  (Wren blinks). Someone without a portrait is drawn as a plain shape in their colour.
- **Backgrounds** are functions in `backgrounds.py`, drawn fresh every frame so things can move
  (the lighthouse beam, the rain). Add one to `BACKGROUNDS` and `bg its-name` shows it.

The game is `game.py`, using the engine's public API: `hearthglyph.engine.novel` reads and shows
the story and `hearthglyph.engine.storyedit` is the editor. The tests in `test_game.py` check the
story reads cleanly and every ending can be reached, the Spanish translation is complete, everything
it names is drawn, and it plays to an ending.
