# Hearth Kingdom: Lady Talos. Chapter one: the siege at Helms Gate.
# A visual novel for hearthglyph. Change anything: `hearthglyph novel talos.story` reads it.
title: Hearth Kingdom: Lady Talos
cast talos = Lady Talos, #ff6ac8, lady
cast halloran = Captain Halloran, #8ab4ff, elder
cast sera = Sera of the Azure Knights, #62d8f8, hero
cast kestrel = Kestrel, #a8e8ff, sprite
cast brannoc = Brannoc, #6a9ae8, beast
cast vlad = Vlad Wilhelmson, #b04aff, void

== alarm
bg gate-hall
music front
flash #ff2a2a
sound zap
The alarms of Helms Gate have been screaming for an hour.
Red light washes the bulkheads. Beyond the great doors, something hammers to be let in, patient as a heartbeat.
show talos grim centre
talos (grim): Report.
show halloran worried left
halloran (worried): The outer wall is gone, my lady. Second and third lances of the plasma knights... they held as long as knights can hold.
talos: How many still stand?
halloran: Of the hundred who rode out with you this morning? Twenty. Perhaps fewer by now.
shake
The doors boom. Dust falls in a fine grey rain from the ceiling seams.
talos (grim): And them?
halloran: Void knights. Hundreds. Archers on the ridge, assassins in the vents, and heavies with shields like slabs of night.
talos: Our own armour, turned black. Our own crest, cut away.
halloran: They were Azure once, my lady. Some of them I trained.
? Talos looks at the twenty who are left.
* Rally them. The gate holds while we do. -> rally {set guard += 2; set courage += 1}
* Fall back to the inner wall and seal it. -> inner {set guard += 1}
* Send them back. She will hold the breach alone. -> alone {set alone; set courage += 2}

== rally
show talos defiant centre
Talos climbs onto a fallen beam so the knights can see her.
talos (defiant): Knights of Hearth! Look at me.
talos: They want this gate because it is the last door before the city. They want it because behind it are your children, your mothers, your homes.
talos: They will not have it while one of us can lift a blade.
show sera ready right
sera (ready): You heard the Lady! Shields up, plasma lit, form on me!
The knights who were stumbling stand straighter. Twenty blue blades ignite at once, a line of cold fire across the hall.
show halloran proud left
halloran (proud): Your father would have said the same, my lady. In fewer words.
talos (sad): He always used fewer words.
-> voice

== inner
show talos grim centre
talos: Everyone behind the inner wall. Wounded first. Halloran, seal it behind the last of us.
halloran: And the outer doors?
talos: Let them have the outer doors. Every step they take inside is a step our archers can see.
show kestrel ready right
kestrel (ready): Then let them come into the light. I've forty arrows and a bad temper.
The survivors pull back through the inner gate. It grinds shut with a sound like a mountain settling.
-> voice

== alone
show talos grim centre
talos (grim): Halloran. Take them through the inner gate and seal it.
halloran (worried): My lady, no.
talos: That is not a request, Captain.
halloran: Your father made me swear to keep you alive.
talos (sad): My father is dead, Halloran. You can't keep a promise to him now. Keep one to me. Get them out.
Halloran stares at her for a long moment, then salutes, fist to the silver crest.
hide halloran
The knights file past her. Not one of them looks back. She is grateful for that.
-> voice

== voice
music crypt
bg breach
flash #b04aff
sound alien
The hammering stops.
In the silence, the gate's speakers crackle, and a voice she has known all her life comes out of them.
show vlad smile right
vlad (smile): Little Talos. You've grown.
talos (defiant): Wilhelmson.
vlad: Honor Guard Wilhelmson, once. Your father's right hand, once. Do you remember sitting on my shoulders at the harvest parade?
talos: I remember you standing behind him when he fell.
vlad: Standing behind him was all I ever did. Thirty years at his back. And when the void opened under the northern deep, what did he do? He sealed it. He left that power sleeping in the dark.
vlad: I went down and woke it.
talos: You crowned yourself in it. You took our knights and turned their light black.
vlad (cold): I gave them a better light. Look closer, little one.
Beyond the breach, the void knights' eyes are glowing. Not violet, she realises. Not quite.
They burn the deep, impossible pink of tourmaline. Her stone. The gem set into her cradle the day she was born.
talos (shaken): That's mine. That colour is mine.
vlad: Your birthstone, yes. The void takes the shape of what it hungers for. I hunger for the heir of Hearth, at my side, as my queen.
vlad: Come out to me, Talos. Come quietly, and I'll let the twenty walk home.
? What does she say?
* Never. -> refuse {set courage += 1}
* "And if I come, they live?" -> bargain {set bargain}
* Say nothing. Raise the holo-shield and walk to the breach. -> shieldwalk {set shield}

== refuse
talos (defiant): My father sealed the void because he knew what it does to people. I'm looking at what it did to you.
talos: You'll have this gate when the last light in Hearth goes out.
vlad (cold): Then I'll put it out.
-> assault

== bargain
talos (grim): And if I come, they live?
vlad (smile): You have my word.
talos: You gave my father your word, Vlad. Every morning for thirty years.
vlad: And I kept it, every morning, until the one I didn't.
She lets the silence answer for her.
if alone -> taken
-> assault

== shieldwalk
show talos shield centre
She does not answer him. She lifts her left arm, and the gauntlet blooms: a lattice of pink light, hexagon on hexagon, wide enough to hide behind.
Then she walks forward, out of the shadow of the gate, into the breach, where every void archer on the ridge can see her.
vlad (cold): Brave. Foolish. Your father's daughter.
talos (defiant): Yes. I am.
-> assault

== assault
music front
bg breach
shake
sound explosion
They come all at once.
Void assassins drop from the vents with twin daggers burning. Lancers sweep the floor with glaives. On the ridge, the archers draw, and a hundred violet arrows hang in the air like a held breath.
if shield -> volley_shield
if alone -> volley_alone
show sera ready left
sera: Shields! Now!
Twenty hex shields flare blue across the line. The arrows hit like hail on a roof. The line bends. It does not break.
set guard += 1
-> melee

== volley_shield
The arrows strike her holo-shield and shatter into sparks of stolen pink.
Behind her, she hears boots. Halloran, Sera, the twenty. They did not stay behind the wall after all.
show halloran proud left
halloran (proud): Forgive the disobedience, my lady.
talos (sad): Just this once.
set guard += 2
-> melee

== volley_alone
She is one woman and a shield, and the arrows are a hundred.
show talos hurt centre
The holo-shield takes the first wave. The second cracks it. The third finds the gap at her shoulder, and the world goes white with pain.
talos (hurt): Not yet. Not yet.
set wounded
-> melee

== melee
show talos defiant centre
The first void knight reaches her and she meets him with the blade.
Her plasma sword wakes in her hand, the ring guard humming, the magenta edge so bright it leaves its shape on her eyes.
Every void blade it touches flickers. For a heartbeat, the stolen pink in them gutters back to plain dark violet, the colour of a bruise.
talos: It's a copy. It's only a copy.
show kestrel ready right
if guard >= 2 -> archers
-> core

== archers
kestrel (ready): Lady! Keep them looking at you!
From the inner wall, Kestrel's archers loose. Blue light streaks over Talos's head and the void lancers fall back in a smoking ragged line.
show brannoc grim right
The floor shakes under heavy boots.
brannoc (grim): Honor Battalion. Coming through.
Brannoc wades into the breach with a tower shield on one arm and a plasma cannon on the other. Where his shield goes, the void does not.
set guard += 1
-> core

== core
music crypt
At the heart of Helms Gate, behind the great doors, the plasma core turns in its cradle: a sphere of pink fire with three rings of light circling it.
Every knight in Hearth was taught what it does. It powers the gate's shields. And, in the oldest drills, the ones no one expected to need, it can be overloaded.
show vlad cold right
vlad (cold): Enough of this. Bring her to me.
The void heavies advance in a wall, hex shields locked edge to edge. Behind them comes Vlad himself, the void wrapped around him like a cloak of falling night.
? The core is in reach. What will she do?
* Turn the core on the void. Burn the copy out with the true colour. -> cleanse [if guard >= 3]
* Overload the core. The gate will fall, but it will take them with it. -> overload
* Order the retreat through the old tunnels. Live, and fight again. -> tunnels
* Face Vlad alone, blade to blade. -> duel [if courage >= 2]

== cleanse
show talos shield centre
talos: Halloran! Open the core's lens to me!
halloran: My lady, it'll burn you!
talos (defiant): It's my colour, Captain. Let's see whose it really is.
flash #ff6ac8
sound powerup
She plunges her sword into the light of the core, and the core answers her.
Pink fire runs up the blade, through the ring guard, into her gauntlet, out through the holo-shield in a wave that rolls across the breach.
Where it touches the void knights, the stolen tourmaline in their eyes goes out. They stagger. Some of them fall to their knees, and some of them, she sees, are weeping.
vlad (shaken): No. No, that's mine. I took it.
talos: You copied it. It was never yours.
shake
The wave hits Vlad and the void around him tears like smoke in a gale. For one moment she sees him as he was: an old knight in battered azure, with a face she remembers smiling.
Then the dark pulls him backwards through the breach, and he is gone.
-> held

== held
music march
bg dawn
show talos triumph centre
show halloran proud left
show sera ready right
When the sun comes up over Helms Gate, it finds the doors still standing.
The void has fallen back from the pass. Some of the black-armoured knights have stayed behind, sitting in the rubble with their helmets in their hands, the pink gone from their eyes.
halloran: Some of them are asking for you, my lady. They're asking to come home.
talos (triumph): Then we'll find them a road home.
talos (grim): But the gate is not the end of it. The void came from somewhere, and it is still there, eating the land.
sera: Envordius Moor. The darkened lands beyond the northern deep.
talos (defiant): Then that is where we go. Sera, ready the Azure Guard. Captain, the gate is yours until I come back.
halloran (worried): You mean to walk into the void, my lady?
talos: I mean to carry the true colour into it, Captain, and burn the copy out of every stone of that moor.
bg breach
A week later, the Azure Guard marches through Helms Gate with Lady Talos at its head, her blade lit, her holo-shield blooming pink against the dark.
Ahead, the moor lies black under a black sky. Behind her, for the first time in a month, the people of Hearth sleep.
end held The gate holds
== overload
show talos grim centre
talos: Halloran. Get everyone out through the inner gate. All of them.
halloran (worried): What are you going to do?
talos (sad): What my father would have done.
She sets her hands on the core's cradle and pulls the safety rings, one, two, three.
The core begins to sing, a single rising note.
if guard >= 3 -> overload_saved
-> last_light

== overload_saved
show brannoc grim right
A gauntlet the size of her head closes over her hands.
brannoc (grim): Begging your pardon, my lady. Battalion takes this one.
talos (shaken): Brannoc, no.
brannoc: Heavies were made to stand where it's hottest. Go. Somebody's got to tell the city who held the gate.
Halloran is dragging her backwards. The last thing she sees is Brannoc's broad blue back, and the core's light swallowing the breach.
flash #ffffff
sound explosion
shake
-> breakout

== last_light
The note rises past hearing. The void knights hear it anyway. Even Vlad hears it, and for the first time all night, he is afraid.
vlad (shaken): Talos. Talos, stop.
talos (sad): Halloran will hold the inner gates. Sera will lead them. The city will have time to arm, and a gate of fire between it and you.
talos: That's all I can give them, Vlad. A fighting chance. It's enough.
vlad: Your life for a chance?
talos (defiant): My life, for theirs.
flash #ffffff
sound explosion
shake
hide all
bg dawn
music title
When the light fades, the kingdom's core has burnt itself out, and the void army that filled the pass is gone, scattered back into the dark beyond the moor.
It will come again. But when it does, it will find every village armed, every wall manned, and every knight of Hearth awake.
They found her sword in the ashes, the ring guard still whole, the blade gone dark.
The knights of Hearth carry it at the head of every march now. They say that, sometimes, at dawn, it glows.
end light The last light of Hearth
== tunnels
show talos grim centre
talos: Everyone to the old tunnels. Now!
halloran: The gate will fall.
talos: Gates can be rebuilt. Knights can't. Go!
They run.
-> breakout

== breakout
music march
bg tunnels
show talos hurt centre
The old tunnels under Helms Gate are dark and cold and smell of a hundred years of dust. Behind them, the mountain groans.
show halloran worried left
halloran: The pass is lost.
talos (grim): The pass is lost. The kingdom isn't. Not yet.
talos: Wilhelmson wanted me, Captain. Not the gate. Me. As long as I'm out of his hands, he hasn't won.
show sera ready right
sera: The outer provinces won't hold, my lady. The void will be in the marches by spring.
talos (grim): Then the marches are dangerous country now, and we'll treat them so. We don't defend every field.
talos (defiant): We hold the inner gates: the palace, the villages, the roads between them. Not one void knight passes those while I'm gathering our strength.
halloran: And when you've gathered it?
talos: Then we come back for Helms Gate. And for every mile he took.
bg dawn
In the months that follow, the borders of Hearth go dark one by one. But behind the inner gates, the lamps stay lit, the children sleep, and in the palace yard, a heiress drills her knights from dawn to dusk.
end breakout The breakout
== duel
show talos defiant centre
show vlad cold right
talos: Vlad! Face me yourself, or are you only brave behind them?
The void heavies part like a door opening.
vlad (smile): I taught you to hold a sword, you know. Before your father ever let you near one.
talos: Then you'll know how this ends.
sound clash
shake
Steel and plasma meet in the breach. His void blade is black at the heart and edged with her stolen colour. Every time they touch, the pink on his blade flickers.
He is stronger. He is faster. He has thirty years of her father's battles in his arms.
But he is fighting with a copy.
if wounded -> taken
flash #ff6ac8
sound powerup
Her blade bites through his guard and into the void around him, and the stolen colour pours out of the wound like light from a cracked lamp.
vlad (shaken): Again. You did that again. Your father did that.
He falls back, and his knights close around him, and drag him away into the dark of the pass.
-> held

== taken
music crypt
show talos hurt centre
show vlad smile right
Her arm will not lift the sword any more.
vlad (smile): There. That wasn't so hard.
The void closes around her like water. The last thing she hears is Halloran, far away, shouting her name.
hide all
bg void-hall
flash #b04aff
She wakes in the northern deep, in a hall of black glass, wearing a gown the colour of her stolen stone.
show vlad smile right
vlad (smile): Your father had a kingdom and no heir worth the name. I have the void and no queen. Marry me, Talos, and Hearth and the void will be one crown.
show talos grim left
talos (grim): You'd wed me to keep what you stole.
vlad: I'd wed you to make it rightfully ours. Say yes, and no one at Helms Gate ever bleeds again.
She lets him think she is considering it. She lets him lead her to the altar. She lets him lean close.
The plasma sword was never taken from her. The void could not hold it; it only hid it.
flash #ff6ac8
sound clash
shake
talos (defiant): Here is my answer, Vlad.
The blade wakes in her hand and goes through his heart, true pink through false, and Vlad Wilhelmson dies with her colour in his eyes, his own again at last.
hide vlad
The void shudders. The black glass hall bows towards her. The crown he made of darkness rolls to her feet.
show talos grim centre
talos (grim): No one else will wear this.
She takes it up. Not to wear it. To rule what it rules.
end taken Queen of the void
