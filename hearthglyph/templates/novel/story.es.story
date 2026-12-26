# __TITLE__ in Spanish: a translation of story.story, to show how one is made.
# Under each line of the story is the same line in Spanish, after "= ". A line left as a
# bare = is shown as the story has it. The title is your own, so it's the same in both;
# change it here to give the Spanish its own. Keep any {flag} as it is.
# Read it with: python game.py --lang es
# A draft: have a Spanish speaker read it before you share it.
language: es
title: __TITLE__
= __TITLE__
cast ada: Ada
= Ada
cast wren: Wren
= Wren

== storm
The storm came in off the sea at dusk, and by midnight it had the whole coast by the throat.
= La tormenta llegó del mar al anochecer, y a medianoche tenía toda la costa agarrada por el cuello.
wren: Ada! There's a ship out there. I saw its light, past the rocks!
= ¡Ada! Hay un barco ahí fuera. ¡He visto su luz, más allá de las rocas!
ada: And the lamp's gone dark. The wick's drowned, or the glass has cracked.
= Y la linterna se ha apagado. O la mecha se ha ahogado, o el cristal se ha roto.
ada: I'll go up. You stay here, where it's dry.
= Subiré yo. Tú quédate aquí, donde está seco.
? What does Wren do?
= ¿Qué hace Wren?
* Stay, as Ada says
= Quedarse, como dice Ada
* Follow her up the stairs
= Seguirla escaleras arriba
* Run for the bell on the quay
= Correr hacia la campana del muelle

== wait
Wren waits by the stove. The wind screams in the chimney. Upstairs, nothing happens for a long time.
= Wren espera junto a la estufa. El viento aúlla en la chimenea. Arriba, no pasa nada durante mucho tiempo.
wren: She's taking too long.
= Está tardando demasiado.
? Wait longer, or go up?
= ¿Esperar más, o subir?
* Wait. She knows what she's doing.
= Esperar. Ella sabe lo que hace.
* Go up after her
= Subir tras ella

== bell
Wren runs out into the rain. The bell on the quay is cold and heavy, and Wren rings it until both arms ache.
= Wren sale corriendo bajo la lluvia. La campana del muelle está fría y pesa, y Wren la toca hasta que le duelen los brazos.
wren: Hear that! Turn away from the rocks!
= ¡Oíd eso! ¡Apartaos de las rocas!
Far out, the ship's light swings. Then it swings back the way it came.
= A lo lejos, la luz del barco se balancea. Luego da la vuelta por donde vino.

== climb
Up the iron stairs, round and round, to the lamp room at the top of the tower.
= Por la escalera de hierro, vuelta tras vuelta, hasta la sala de la linterna en lo alto de la torre.
ada: The wick's sound. It's the wind: it blows the flame out as fast as I light it.
= La mecha está bien. Es el viento: apaga la llama tan rápido como la enciendo.
wren: What do we do?
= ¿Qué hacemos?
ada: We hold the light, the two of us, and hope it's enough.
= Sostenemos la luz, las dos, y esperamos que baste.

== brave_idea
wren: Then we block the wind. My coat, over the broken pane!
= Entonces tapamos el viento. ¡Mi abrigo, sobre el cristal roto!
ada: ...That might work.
= ...Eso podría funcionar.

== lit
The lamp catches. The great lens turns, and the beam goes out across the water.
= La linterna prende. La gran lente gira, y el haz sale por encima del agua.

== home
By dawn the storm has blown itself out. The ship lies at anchor in the bay, safe, every sailor aboard.
= Al amanecer la tormenta se ha agotado. El barco está anclado en la bahía, a salvo, con todos los marineros a bordo.
ada: The bell, the coat... You'll make a keeper yet.
= La campana, el abrigo... Todavía serás farera.
wren: Does that mean I get to light the lamp tomorrow?
= ¿Eso quiere decir que mañana enciendo yo la linterna?
ada: It means you get to clean the glass tomorrow. Every pane.
= Quiere decir que mañana limpias tú el cristal. Todos los paneles.
end keeper: The new keeper
= La nueva farera

== long_night
The light holds, barely, all through the night. When the sun comes up, there's no ship to be seen: gone into harbour, or gone down. No one at Gull Point ever learns which.
= La luz aguanta, a duras penas, toda la noche. Cuando sale el sol, no se ve ningún barco: o llegó a puerto, o se hundió. En Gull Point nadie llega a saber cuál de las dos.
ada: We did what we could, Wren.
= Hicimos lo que pudimos, Wren.
end night: A long night
= Una noche larga
