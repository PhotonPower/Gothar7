-- Wachgänge (Gothic: Wachen, die ihre Runde gehen). Eine Route ist Inhalt: eine Folge von Wegpunkten mit einem
-- kurzen Halt an jedem Punkt, im Kreis (`loop = true`) oder hin und zurück (Vorgabe):
--
--   Patrols.burg_ring = { "WP_BURG_PATROL_RING_00", "WP_BURG_PATROL_RING_01", ..., wait = 3, loop = false }
--
-- Der Tagesablauf nennt sie im Eintrag des Zustands `zs_patrol`; `at` ist der Punkt, an dem die Runde beginnt
-- (ein Punkt der Route, sonst der erste):
--
--   { from = "06:00", to = "18:00", state = "zs_patrol", at = "WP_BURG_PATROL_RING_00", patrol = "burg_ring" }
--
-- Wird der Wachgang unterbrochen (Warnung, Kampf, Dialog), geht er danach am letzten Punkt weiter. Zwischen zwei
-- Punkten sucht npc_goto den Weg über das Wegnetz: Die Punkte müssen nicht benachbart sein.

Patrols = Patrols or {}

local PatrolDefaults = {
    wait = 3,         -- Sekunden Halt an jedem Punkt
    look_chance = 0.3, -- so oft sieht er sich beim Halt um (an den Enden einer offenen Runde immer)
}

local progress = {} -- npc -> { route = name, index = n, step = 1 | -1 }

local function minute_of(text)
    local h, m = tostring(text or ""):match("^(%d+):(%d+)")
    return h and tonumber(h) * 60 + tonumber(m) or nil
end

local function in_window(minute, from, to)
    if from == nil or to == nil then
        return false
    end
    to = to % 1440
    if from <= to then
        return minute >= from and minute < to
    end
    return minute >= from or minute < to -- über Mitternacht
end

--- Der Name der Route, die der Tagesablauf des NPCs für den Eintrag mit diesem Ort nennt (bei mehreren
--- Einträgen mit demselben Ort der zur Uhrzeit), sonst nil.
function patrol_route_of(npc, at)
    local rtn = npc_state(npc).routine
    local entries = rtn ~= "" and instance("Routine", rtn) or nil
    if not entries then
        return nil
    end
    local now = minute_of(where().time) or 0
    local found
    for _, e in ipairs(entries) do
        if e.state == "zs_patrol" and e.patrol and string.lower(e.at or "") == string.lower(at or "") then
            if in_window(now, minute_of(e.from), minute_of(e.to)) then
                return e.patrol
            end
            found = found or e.patrol
        end
    end
    return found
end

local function index_of(route, point)
    point = string.lower(point or "")
    for i, p in ipairs(route) do
        if string.lower(p) == point then
            return i
        end
    end
    return nil
end

--- Der nächste Punkt einer Route nach `index` in Richtung `step`: im Kreis wieder vorn, sonst an den Enden kehrt.
--- Gibt den neuen Index und die Richtung zurück.
function patrol_next(route, index, step)
    local n = #route
    if n <= 1 then
        return 1, 1
    end
    local next = index + step
    if next > n or next < 1 then
        if route.loop then
            return (next - 1) % n + 1, step
        end
        step = -step
        next = index + step
    end
    return next, step
end

--- Der Stand eines Wachgangs (Debug, Tests): Route, Index und Richtung, oder nil.
function patrol_state(npc)
    local p = progress[npc]
    if not p then
        return nil
    end
    return { route = p.route, index = p.index, step = p.step, point = Patrols[p.route][p.index] }
end

--- Halt an einem Punkt: warten, ab und zu (an den Enden einer offenen Runde immer) umsehen.
local function halt(npc, route, index)
    local wait = route.wait or PatrolDefaults.wait
    local at_end = not route.loop and (index == 1 or index == #route)
    if wait > 0 and (at_end or math.random() < PatrolDefaults.look_chance) then
        npc_play(npc, "idle_look")
        npc_wait(npc, math.max(wait, 3))
        npc_stop(npc)
    elseif wait > 0 then
        npc_wait(npc, wait)
    end
end

State "zs_patrol" {
    begin = function(npc, at)
        local name = patrol_route_of(npc, at)
        local route = name and Patrols[name]
        if not route or #route == 0 then
            print(string.format("zs_patrol: %s has no patrol route for %s", npc, tostring(at)))
            progress[npc] = nil
            npc_goto(npc, at) -- ohne Route: Wache stehen am Ort
            npc_turn(npc, at)
            npc_play(npc, "guard")
            return
        end
        local p = progress[npc]
        if not p or p.route ~= name or not route[p.index] then
            p = { route = name, index = index_of(route, at) or 1, step = 1 }
            progress[npc] = p
        end
        npc_goto(npc, route[p.index])
        halt(npc, route, p.index)
    end,
    loop = function(npc, seconds)
        local p = progress[npc]
        if not p then
            return nil -- steht Wache (ohne Route)
        end
        local route = Patrols[p.route]
        if not route or #route == 0 then
            return "done"
        end
        -- Die Befehlsliste ist leer: angekommen (oder der Weg war versperrt, npc_blocked) - weiter zum nächsten.
        p.index, p.step = patrol_next(route, math.min(p.index, #route), p.step)
        npc_goto(npc, route[p.index])
        halt(npc, route, p.index)
    end,
}
