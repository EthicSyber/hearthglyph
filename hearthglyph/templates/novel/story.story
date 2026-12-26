# __TITLE__: a visual novel, written as plain text.
# Edit it with:  python game.py --edit   (a map of the scenes, mistakes as you type, ctrl+t to play)
title: __TITLE__
start: storm

cast ada = Ada, #ffcf8a, lady
cast wren = Wren, #8ad0ff, child

== storm
bg shore
music title
The storm came in off the sea at dusk, and by midnight it had the whole coast by the throat.
show wren left
wren: Ada! There's a ship out there. I saw its light, past the rocks!
show ada worried right
ada (worried): And the lamp's gone dark. The wick's drowned, or the glass has cracked.
ada: I'll go up. You stay here, where it's dry.
? What does Wren do?
* Stay, as Ada says -> wait
* Follow her up the stairs -> climb {set brave}
* Run for the bell on the quay -> bell {set brave; set bell}

== wait
Wren waits by the stove. The wind screams in the chimney. Upstairs, nothing happens for a long time.
wren: She's taking too long.
? Wait longer, or go up?
* Wait. She knows what she's doing. -> long_night
* Go up after her -> climb

== bell
sound zap
Wren runs out into the rain. The bell on the quay is cold and heavy, and Wren rings it until both arms ache.
wren (glad): Hear that! Turn away from the rocks!
Far out, the ship's light swings. Then it swings back the way it came.
-> climb

== climb
bg lamp-room
hide all
Up the iron stairs, round and round, to the lamp room at the top of the tower.
show ada worried right
ada (worried): The wick's sound. It's the wind: it blows the flame out as fast as I light it.
show wren left
if brave -> brave_idea
wren: What do we do?
ada: We hold the light, the two of us, and hope it's enough.
-> lit

== brave_idea
wren: Then we block the wind. My coat, over the broken pane!
ada: ...That might work.
set coat
-> lit

== lit
flash #fff0c0
The lamp catches. The great lens turns, and the beam goes out across the water.
if coat -> home
-> long_night

== home
bg shore
show ada right
show wren glad left
By dawn the storm has blown itself out. The ship lies at anchor in the bay, safe, every sailor aboard.
ada: The bell, the coat... You'll make a keeper yet.
wren (glad): Does that mean I get to light the lamp tomorrow?
ada: It means you get to clean the glass tomorrow. Every pane.
end keeper The new keeper

== long_night
bg shore
show ada right
show wren left
The light holds, barely, all through the night. When the sun comes up, there's no ship to be seen: gone into harbour, or gone down. No one at Gull Point ever learns which.
ada: We did what we could, Wren.
end night A long night
