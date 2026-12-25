# __TITLE__

A rhythm game, made with [hearthglyph](https://github.com/EthicSyber/hearthglyph)'s synth, songs
and rhythm engine.

```sh
pip install -r requirements.txt
python game.py                          # the menu: the songs, how hard, the best scores
python game.py --song 2 --hard          # straight into the second song
python game.py --tracker 1              # write the first song in the tracker
python game.py --beat                   # make a new beat in the step sequencer
pytest                                  # the tests
```

## Playing

Notes fall down four lanes in time with the song. Press the lane's key (`d f j k`, or the arrows)
as each note reaches the line: right on the beat is *perfect*, a little off *good*, further off
*ok*, and a note let past is a *miss*. Hits in a row build a combo that multiplies the score, and
the end gives a grade from the accuracy. In the menu, `←→` choose how hard (easy keeps to the
beat, normal adds the off-beats, hard everything) and the best score for each song is kept. `q`
leaves.

## Making it yours

- **The songs** are tracker files in `songs/`, played in the order of their names. `python game.py
  --tracker 1` (or `t` in the menu) opens one in the tracker: the keyboard is a piano, space plays
  it, ctrl+s saves. Add a file and it's in the game.
- **The notes** are charted from each song: the kick drum down the left lane, the snare and toms
  down the right, and the lead channel's tune in the middle two (lower notes left, higher right).
  Write a busier drum part and the song gets harder; a tune that leaps about makes the middle
  lanes dance.
- **A new song** can start in the step sequencer (`python game.py --beat`, or *Make a beat* in the
  menu): switch steps on and off on a grid, and ctrl+s saves it in `songs/` as a song. Its bass and
  lead rows become the tune.
- **Bring in a MIDI file** from any music program: in the tracker, `F` brings one in, and ctrl+s
  saves it as a song.

The game is `game.py`, using the engine's public API: `hearthglyph.games.beat` (`chart`, `Judge`,
`BeatScene`), `hearthglyph.term.music` and the tracker and sequencer. The tests in `test_game.py`
check that every song charts and doesn't clip, that a perfect play gets an S, and that the menu
works; run them with `pytest`.
