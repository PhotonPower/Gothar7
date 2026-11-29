-- Dialoge auf der Burg Engelberg (eigene Texte nach ADR 0008): Herr Konrad von Engelberg mit einem kleinen
-- Botengang zum Vogt in der Stadt (quests/engelberg_letter.lua), Frau Irmgard, die Wachen und das Gesinde.

Info "dia_burg_konrad_greet" {
    npc = "npc_burg_konrad",
    important = true,
    run = function(npc)
        say(npc, "Ein Fremder in meinem Hof. Meine Wachen haben dich schon gesehen, als du unten an der Kehre warst.")
        say(npc, "Solange du dein Schwert stecken lässt, bist du auf Engelberg willkommen.")
    end,
}

Info "dia_burg_konrad_who" {
    npc = "npc_burg_konrad",
    nr = 1,
    description = "Wer seid Ihr?",
    run = function(npc)
        say(npc, "Konrad von Engelberg, Ritter und Herr dieser Burg. Mein Vater hat sie gebaut, mein Großvater den Berg gerodet.")
        say(npc, "Ich halte sie für den Grafen. Und ich halte sie gut.")
    end,
}

Info "dia_burg_konrad_castle" {
    npc = "npc_burg_konrad",
    nr = 2,
    description = "Erzählt mir von der Burg.",
    run = function(npc)
        say(npc, "Eine Ringmauer, ein Zwinger zum Grat hin, der Bergfried und der Palas. Mehr braucht es nicht.")
        say(npc, "Das Tor hat ein Fallgatter. Wer hier herein will, kommt über den Burgweg, und den sehen wir vom ersten Schritt an.")
        say(npc, "Sechs Mann halten Wache, Tag und Nacht. Auf der Mauer, im Zwinger und am Tor.")
    end,
}

Info "dia_burg_konrad_angel" {
    npc = "npc_burg_konrad",
    nr = 3,
    description = "Warum steht ein Engel in Eurem Wappen?",
    run = function(npc)
        say(npc, "Der Berg hieß schon Engelberg, bevor hier ein Stein auf dem anderen lag.")
        say(npc, "Die Alten erzählen, ein Engel habe auf dem Gipfel gestanden und ins Tal geschaut, als die ersten Siedler kamen.")
        say(npc, "Mein Großvater hat ihn ins Wappen genommen. Ein Engel, der wacht. Nichts anderes tun wir hier oben.")
    end,
}

Info "dia_burg_konrad_town" {
    npc = "npc_burg_konrad",
    nr = 4,
    permanent = true,
    description = "Was habt Ihr mit Leonberg zu schaffen?",
    run = function(npc)
        say(npc, "Die Stadt hat ihre Mauern und ihren Vogt. Ich habe den Berg darüber.")
        say(npc, "Von meinem Wehrgang sehe ich jede Straße, die nach Leonberg führt. Was dort kommt, sehe ich lange vor dem Torwächter.")
        say(npc, "Reinhard unten im Schloss treibt die Abgaben ein. Ich sorge dafür, dass es etwas gibt, das man eintreiben kann.")
    end,
}

Info "dia_burg_konrad_errand" {
    npc = "npc_burg_konrad",
    nr = 5,
    description = "Kann ich Euch einen Dienst erweisen?",
    condition = function()
        return quest_status("quest_burg_letter") == "none"
    end,
    run = function(npc)
        say(npc, "Vielleicht. Meine Wachen sehen seit Tagen nachts Feuer im Wald, westlich der Stadt.")
        say(npc, "Bring diesen Brief zu Reinhard, dem Vogt. Er sitzt im Schloss in der Stadt. Gib ihn keinem anderen.")
        give_item("it_letter_engelberg")
        quest_start("quest_burg_letter")
    end,
}

Info "dia_burg_konrad_errand_done" {
    npc = "npc_burg_konrad",
    nr = 6,
    description = "Der Vogt hat Euren Brief.",
    condition = function()
        return quest_status("quest_burg_letter") == "success"
    end,
    run = function(npc)
        say(npc, "Gut. Dann wissen sie unten jetzt, was wir hier oben sehen.")
        say(npc, "Du bist zuverlässig. Das merke ich mir.")
    end,
}

-- Frau Irmgard
Info "dia_burg_irmgard_who" {
    npc = "npc_burg_irmgard",
    nr = 1,
    description = "Wer seid Ihr, Herrin?",
    run = function(npc)
        say(npc, "Irmgard von Engelberg. Mein Mann führt die Wachen, ich führe alles andere.")
    end,
}

Info "dia_burg_irmgard_life" {
    npc = "npc_burg_irmgard",
    nr = 2,
    permanent = true,
    description = "Wie lebt es sich hier oben?",
    run = function(npc)
        say(npc, "Im Sommer sieht man bis zu den Bergen der Alb. Im Winter sieht man nur Nebel und hört den Wind an den Zinnen.")
        say(npc, "Und jedes Fass Wein muss den Burgweg herauf. Frag die Knechte, was sie davon halten.")
    end,
}

-- Die Wachen
Info "dia_burg_gate_day_hello" {
    npc = "npc_burg_gate_day",
    nr = 1,
    permanent = true,
    description = "Was ist das hier für eine Burg?",
    run = function(npc)
        say(npc, "Engelberg. Herr Konrad sitzt hier, und wir passen auf, dass es so bleibt.")
    end,
}

Info "dia_burg_gate_night_hello" {
    npc = "npc_burg_gate_night",
    nr = 1,
    permanent = true,
    description = "Alles ruhig?",
    run = function(npc)
        say(npc, "Nachts ist es hier oben immer ruhig. Bis es das nicht mehr ist.")
    end,
}

Info "dia_burg_ring_day_hello" {
    npc = "npc_burg_ring_day",
    nr = 1,
    permanent = true,
    description = "Was siehst du von hier oben?",
    run = function(npc)
        say(npc, "Die ganze Stadt, die Straße nach Westen und jeden, der den Burgweg heraufkommt. Dich auch.")
    end,
}

Info "dia_burg_ring_night_hello" {
    npc = "npc_burg_ring_night",
    nr = 1,
    permanent = true,
    description = "Kalt auf der Mauer?",
    run = function(npc)
        say(npc, "Der Wind kommt vom Grat. Im Winter frieren dir die Finger am Schwertgriff fest.")
    end,
}

Info "dia_burg_zwinger_day_hello" {
    npc = "npc_burg_zwinger_day",
    nr = 1,
    permanent = true,
    description = "Was bewachst du hier?",
    run = function(npc)
        say(npc, "Den Zwinger. Wer über die Außenmauer klettert, steht hier zwischen zwei Mauern. Und vor mir.")
    end,
}

Info "dia_burg_zwinger_night_hello" {
    npc = "npc_burg_zwinger_night",
    nr = 1,
    permanent = true,
    description = "Gehst du hier die ganze Nacht auf und ab?",
    run = function(npc)
        say(npc, "Hin und her, bis die Sonne kommt. Irgendwer muss es tun.")
    end,
}

-- Das Gesinde
Info "dia_burg_cook_hello" {
    npc = "npc_burg_cook",
    nr = 1,
    permanent = true,
    description = "Was gibt es heute zu essen?",
    run = function(npc)
        say(npc, "Für die Herrschaft Wildbret, für die Wachen Hirsebrei. Und für dich, was übrig bleibt.")
    end,
}

Info "dia_burg_servant_m_hello" {
    npc = "npc_burg_servant_m",
    nr = 1,
    permanent = true,
    description = "Viel Holz für eine Burg.",
    run = function(npc)
        say(npc, "Die Küche frisst es, die Kamine im Palas fressen es. Und hinauf tragen muss ich es auch.")
    end,
}

Info "dia_burg_maid_hello" {
    npc = "npc_burg_maid",
    nr = 1,
    permanent = true,
    description = "Fegst du den ganzen Tag?",
    run = function(npc)
        say(npc, "Jeder Karren bringt Dreck vom Burgweg herein. Und die Wachen erst, mit ihren Stiefeln.")
    end,
}

Info "dia_burg_lady_maid_hello" {
    npc = "npc_burg_lady_maid",
    nr = 1,
    permanent = true,
    description = "Du dienst der Herrin?",
    run = function(npc)
        say(npc, "Seit sie aus Calw heraufgekommen ist. Sie ist streng, aber gerecht.")
    end,
}
