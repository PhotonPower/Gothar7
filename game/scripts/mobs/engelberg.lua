-- Mobs der Burg Engelberg (W9-3): die Verliestür im Sockel des Bergfrieds ist verschlossen. Den Schlüssel tragen
-- Herr Konrad und die Torwachen; mit einem Dietrich geht es auch. welt setzt beim Vob MOB_BURG_TUER_VERLIES
-- components.mob.definition = "mob_burg_door_verlies" (sonst bleibt es eine einfache Tür).
Mob "mob_burg_door_verlies" {
    name = "Verliestür",
    type = "door",
    lock = "RLLRLR",
    key = "it_key_burg_verlies",
    owner = "castle_guard", -- die Burgwache darf sie öffnen; wer sonst aufsperrt, wird gesehen
}
