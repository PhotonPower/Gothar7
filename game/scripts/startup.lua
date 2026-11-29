-- Start: Hilfen für die Konsole und Reaktion auf Weltwechsel (Beispielinhalt M7).
local util = require "lib.util" -- (Beispiel für require)

on("world_loaded", function(world, restored)
    if restored then
        return -- from a save game: Story is the saved one
    end
    Story.visits = (Story.visits or 0) + 1
    print(string.format("Welt geladen: %s (Besuch %d)", world, Story.visits))
end)


--- Setzt die Leute des Testlagers an die Orte ihres Tagesablaufs (Beispielinhalt M9; Konsole oder --exec).
function camp_people()
    for _, npc in ipairs({ "npc_gate_guard", "npc_farmer_woman", "npc_woodcutter", "npc_old_man", "npc_camp_hexer" }) do
        insert_npc(npc)
    end
end

--- Setzt die Bewohner Leonbergs an die Orte ihres Tagesablaufs (Leonberg lebt; Konsole oder automatisch beim Laden).
function leonberg_people()
    for _, npc in ipairs({ "npc_leo_smith", "npc_leo_innkeeper", "npc_leo_baker", "npc_leo_market",
                           "npc_leo_guard_lower", "npc_leo_guard_upper", "npc_leo_farmer", "npc_leo_citizen",
                           -- welt Phase 1: die Handwerker und Händler
                           "npc_leo_baker_husband", "npc_leo_butcher", "npc_leo_joiner", "npc_leo_potter",
                           "npc_leo_goldsmith", "npc_leo_cloth_merchant", "npc_leo_tailor", "npc_leo_herbalist",
                           "npc_leo_bather", "npc_leo_merchant_m", "npc_leo_merchant_f",
                           -- Kirche, Bettler und Musik
                           "npc_leo_priest", "npc_leo_monk_1", "npc_leo_monk_2", "npc_leo_beggar_m",
                           "npc_leo_beggar_f", "npc_leo_musician",
                           -- das Schloss (F1, welt #447)
                           "npc_leo_vogt", "npc_leo_castle_guard_day", "npc_leo_castle_guard_night",
                           "npc_leo_castle_cook", "npc_leo_castle_scribe",
                           -- Burg Engelberg (W9)
                           "npc_burg_konrad", "npc_burg_irmgard", "npc_burg_gate_day", "npc_burg_gate_night",
                           "npc_burg_ring_day", "npc_burg_ring_night", "npc_burg_zwinger_day",
                           "npc_burg_zwinger_night", "npc_burg_cook", "npc_burg_servant_m", "npc_burg_maid",
                           "npc_burg_lady_maid" }) do
        insert_npc(npc)
    end
end

-- Entscheidung des Projektinhabers (L2): Beim Laden von Leonberg sind seine Bewohner da, wie Gothics Startup-Skripte.
-- Aus einem Spielstand (`restored`) kommen sie mit ihm (M15).
on("world_loaded", function(world, restored)
    if not restored and world:find("leonberg/leonberg.g7world", 1, true) then
        leonberg_people()
    end
end)
