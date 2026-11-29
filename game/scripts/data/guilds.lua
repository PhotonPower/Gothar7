-- Gilden (data/ lädt nach lib/, vor dem Inhalt). Einstellungen untereinander folgen mit M9.
Guilds = {
    farmer = { name = "Bauern" },
    guard = { name = "Wachen" },
    hunter = { name = "Jäger" },
    outcast = { name = "Ausgestoßene" },
}

-- Einstellungen der Gilden zueinander (Gothic: freundlich, neutral, feindlich); was fehlt, ist neutral.
-- Die KI wertet sie mit M9 aus.
Attitudes = {
    guard = { outcast = "hostile", farmer = "friendly" },
    farmer = { guard = "friendly" },
    outcast = { guard = "hostile" },
}

--- Einstellung von Gilde `a` zu Gilde `b`: "friendly", "neutral" oder "hostile".
function attitude(a, b)
    if a == b then
        return "friendly"
    end
    local row = Attitudes[a]
    return row and row[b] or "neutral"
end

-- Tiere (M9 Teil D): eigene Gilden; ihr Verhalten steht in data/creatures.lua.
Guilds.wolf = { name = "Wölfe" }
Guilds.keiler = { name = "Keiler" }
Guilds.laufvogel = { name = "Laufvögel" }

-- Bürger der Stadt (Leonberg lebt): den Wachen und Bauern freundlich gesinnt.
Guilds.citizen = { name = "Bürger" }
Attitudes.citizen = { guard = "friendly", farmer = "friendly" }
Attitudes.guard.citizen = "friendly"

-- Monster des Dungeons (D6)
Guilds.gatterbock = { name = "Gatterböcke" }
Guilds.mauerschlupfer = { name = "Mauerschlupfer" }
Guilds.mauerkriecher = { name = "Mauerkriecher" }
Guilds.kristallkrebs = { name = "Kristallkrebse" }
Guilds.kellermutter = { name = "Kellermutter" }
Guilds.beinhauswart = { name = "Beinhauswarte" }
Guilds.brunnenmolch = { name = "Brunnenmolche" }

-- Die Wachen der Burg Engelberg (Burgwache): Kameraden der Stadtwache, den Bürgern und Bauern freundlich gesinnt,
-- den Ausgestoßenen feindlich. Zum Helden neutral wie die Stadtwache (Gilden-Tabelle; Ärger nach ai/attitudes.lua).
Guilds.castle_guard = { name = "Burgwache" }
Attitudes.castle_guard = { guard = "friendly", citizen = "friendly", farmer = "friendly", outcast = "hostile" }
Attitudes.guard.castle_guard = "friendly"
Attitudes.citizen.castle_guard = "friendly"
Attitudes.farmer.castle_guard = "friendly"
Attitudes.outcast.castle_guard = "hostile"
