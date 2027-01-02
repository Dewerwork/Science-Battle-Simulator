--[[ Battle Sim table script (Global) for Tabletop Simulator.

Shows a game that army_referee runs (through scripts/tts_bridge.py) and sends back what the
player chooses and what the dice show. docs/TTS_TABLE.md says how to set it up.

The referee measures in inches on a 72 x 48 table whose corner (0, 0) is army A's left;
world() and inches() below turn that into this table's coordinates. ]]

VERSION = "2027-01-02b"        -- shown in the panel: tells which copy of this script a table has
BRIDGE = "http://127.0.0.1:39500"
CENTER = {x = 0, z = 0}        -- the middle of the play area
SURFACE = 1.0                  -- height of the play area: read from where the models stand
DICE_AT = {x = 0, z = -32}     -- where dice are rolled: off the table, on army A's side
GRAVEYARD = {x = 44, z = 0}    -- where removed models wait (they come back after an undo)
MAX_DICE = 40                  -- dice on the table at once; bigger rolls come in several throws
PLAYER_SIDE = 0                -- the side the person plays (0 = army A)
-- The Battle Sim table save (scripts/make_tts_save.py) fills in LAYOUT: the script then
-- lays out the mat, the terrain and the objectives itself when the save is first loaded.
LAYOUT = nil

local setup = nil              -- the referee's "setup" message
local state = nil              -- its latest "state"
local units = {}               -- referee unit id -> {models = {objects}, name, lost = {objects}}
local of_object = {}           -- object guid -> referee unit id
local queue, busy, next_message, polling, connected = {}, false, 0, false, false
local game = nil                 -- which run of the program the messages belong to
local question = nil           -- the "ask" being answered
local choice = {}              -- what the player picked so far for it
local log_lines = {}
local acting = nil             -- the referee's last "act": {what, unit, foe}
local arrows = {}              -- lines for the acting unit's moves and attacks
local stood = {}               -- unit id -> {x, y} at the state before, to show moves
local dice_text = ""           -- the card's line about the dice being rolled
local shown = {round = 0, owner = {}, wounds = {}}        -- what the effects last showed

-- For tests: what the script is waiting for, and the units it matched.
function bs_question() return question end
function bs_units() return units end

-- ---------------------------------------------------------------- coordinates
-- TURN is 1 when the player's army waits on the low-z side of the table and -1 when it
-- waits on the other: the play area is then turned around its middle, so that the
-- player's deployment zone is always the one nearest to the player's army.
TURN = 1
function world(x, y, up)
    return {x = CENTER.x + TURN * (x - 36), y = SURFACE + (up or 0), z = CENTER.z + TURN * (y - 24)}
end
function inches(p)
    return TURN * (p.x - CENTER.x) + 36, TURN * (p.z - CENTER.z) + 24
end

-- ---------------------------------------------------------------- the table itself
-- Only on the Battle Sim table save: a floor, the mat, a flat tile for every piece of
-- terrain (flat so that models can stand in it) and the words that say what is what.
-- Sizes are set from what the object measures, not from what a block is assumed to be.
local PIECE = "battle_sim_table"
local NEW_PIECE = "battle_sim_new_unit"        -- models made by this script, for Spawn and Split
local TILE = {
    ruin = {0.45, 0.45, 0.48}, forest = {0.1, 0.33, 0.12}, barricades = {0.5, 0.36, 0.2},
    swamp = {0.16, 0.36, 0.38}, minefield = {0.5, 0.16, 0.14},
}

local function slab(name, x, z, wide, deep, top, thick, color)
    spawnObject({
        type = "BlockSquare", position = {x = x, y = top - thick / 2, z = z}, rotation = {x = 0, y = 0, z = 0},
        callback_function = function(o)
            o.setLock(true)
            local size, scale = o.getBoundsNormalized().size, o.getScale()
            local function fit(want, has, now) return has > 0.001 and now * want / has or want end
            o.setScale({x = fit(wide, size.x, scale.x), y = fit(thick, size.y, scale.y), z = fit(deep, size.z, scale.z)})
            o.setPosition({x = x, y = top - thick / 2, z = z})
            o.setColorTint(color)
            o.setName(name)
            o.addTag(PIECE)
            o.interactable = false
        end,
    })
end

local function words(text, x, z, size, color)
    pcall(function()
        spawnObject({
            type = "3DText", position = {x = x, y = 0.25, z = z}, rotation = {x = 90, y = 0, z = 0},
            callback_function = function(o)
                o.TextTool.setValue(text)
                o.TextTool.setFontSize(size)
                o.TextTool.setFontColor(color)
                o.setLock(true)
                o.addTag(PIECE)
                o.interactable = false
            end,
        })
    end)
end

function build_table()
    if not LAYOUT then return end
    SURFACE, DICE_AT, GRAVEYARD = 0.1, {x = -50, z = 0}, {x = 44, z = 0}
    for _, o in ipairs(getObjects()) do
        if o.hasTag(PIECE) then return end                  -- laid out before: the save keeps the pieces
    end
    slab("Floor", 0, 0, 132, 100, 0, 1, {0.16, 0.16, 0.18})
    slab("Battlefield", 0, 0, LAYOUT.width, LAYOUT.depth, 0.05, 0.05, {0.3, 0.42, 0.22})
    for _, t in ipairs(LAYOUT.terrain) do
        local x, z = (t.x0 + t.x1) / 2 - LAYOUT.width / 2, (t.y0 + t.y1) / 2 - LAYOUT.depth / 2
        slab(t.name .. " (" .. t.effects .. ")", x, z, t.x1 - t.x0, t.y1 - t.y0, 0.1, 0.05, TILE[t.name] or {0.4, 0.4, 0.4})
        words(t.name:upper() .. "\n" .. t.effects, x, z + (t.y1 - t.y0) / 4, 40, {1, 1, 1})
    end
    for k, o in ipairs(LAYOUT.objectives) do
        words(tostring(k), o[1] - LAYOUT.width / 2, o[2] - LAYOUT.depth / 2 - 1.6, 60, {1, 0.9, 0.3})
    end
    words("YOUR ARMY WAITS HERE", 0, -38, 70, {0.5, 0.75, 1})
    words("THE AI'S ARMY WAITS HERE", 0, 38, 70, {1, 0.55, 0.45})
    words("DICE", -50, 12, 70, {0.8, 0.8, 0.8})
    words("CASUALTIES", 50, -24, 70, {0.8, 0.8, 0.8})
    printToAll("Battle Sim table laid out. Put the two imported armies on the dark floor, one on each long side.", {0.5, 0.8, 1})
end

-- ---------------------------------------------------------------- the link
local function encode(text)
    return (text:gsub("[^%w%-_%.~]", function(c) return string.format("%%%02X", string.byte(c)) end))
end

function answer(line)
    question = nil
    choice = {}
    show_prompt("")
    WebRequest.get(BRIDGE .. "/answer?line=" .. encode(line), function(r)
        if r.is_error then say_local("[ff6666]Could not reach the Battle Sim program: " .. tostring(r.error)) end
    end)
end

-- Says in the panel's first line what the link is doing, so that a table that does not
-- connect shows where it stops: the script not running, a request the game never answers,
-- or a request that fails and why.
local hosts = {BRIDGE, "http://localhost:39500"}
local host, tries, asked_at = 1, 0, 0

local function poll()
    if polling then
        if os.time() - asked_at < 10 then return end
        -- No answer and no error for ten seconds: the game is holding the request back.
        set_status(false, "try " .. tries .. ": the game sent no answer to the request for 10 seconds. "
            .. "It may be waiting for you to allow the script to use the network")
        host = host % #hosts + 1
    end
    polling = true
    tries = tries + 1
    asked_at = os.time()
    BRIDGE = hosts[host]
    if not connected and tries <= 3 then set_status(false, "try " .. tries .. ": asking " .. BRIDGE) end
    local asked, problem = pcall(WebRequest.get, BRIDGE .. "/poll?wait=0&after=" .. next_message, function(r)
        polling = false
        if r.is_error or r.response_code ~= 200 then
            if connected then say_local("[ff6666]Lost the Battle Sim program.") end
            connected = false
            -- Why, in the panel: a refused request (the game's Network Access setting) reads
            -- differently from a program that is not running.
            local why = r.is_error and tostring(r.error):gsub("[^\32-\126]", "") or ("answer " .. tostring(r.response_code))
            if why:find("refused", 1, true) then
                -- Nothing listens on this PC: the game has not been started in the Battle Sim window.
                set_status(false, 'press "Start the game" in the Battle Sim window on this PC')
            else
                set_status(false, "try " .. tries .. ", " .. BRIDGE .. ": " .. why)
            end
            host = host % #hosts + 1
            return
        end
        local ok, reply = pcall(JSON.decode, r.text)
        if not ok or type(reply) ~= "table" then
            set_status(false, "try " .. tries .. ": the answer could not be read: " .. tostring(reply))
            return
        end
        if not connected then
            connected = true
            set_status(true)
        end
        if reply.game ~= game or reply.next < next_message then   -- another game: read it from its start
            game, next_message = reply.game, 0
            shown = {round = 0, owner = {}, wounds = {}}
            queue, busy, question = {}, false, nil
            return
        end
        next_message = reply.next
        for _, m in ipairs(reply.messages or {}) do table.insert(queue, m) end
        pump()
    end)
    if not asked then
        polling = false
        set_status(false, "try " .. tries .. ": the game refused the request: " .. tostring(problem))
    end
end

function pump()
    if busy or #queue == 0 then return end
    busy = true
    local m = table.remove(queue, 1)
    local ok, problem = pcall(handle, m, function()
        busy = false
        pump()
    end)
    if not ok then
        say_local("[ff6666]Battle Sim script error: " .. tostring(problem))
        busy = false
    end
end

-- ---------------------------------------------------------------- messages
function handle(m, done)
    if m.t == "setup" then
        setup = m
        draw_table()
        read_armies()
        done()
    elseif m.t == "state" then
        state = m
        -- A unit that was not deployed yet has no place: it stays where its army waits.
        for _, u in ipairs(state.units) do
            if u.where == "table" and u.x == 0 and u.y == 0 then u.where = "waiting" end
        end
        note_moves()
        show_banner()
        show_state(done)
    elseif m.t == "say" then
        say_local(m.text)
        card_result(m.text)
        Wait.time(done, 0.4)
    elseif m.t == "act" then
        show_act(m)
        Wait.time(done, m.what == "activate" and 0.9 or 0.6)
    elseif m.t == "roll" then
        roll_dice(m, done)
    elseif m.t == "ask" then
        ask(m)
        done()
    elseif m.t == "refused" then
        say_local("[ffaa44]Not allowed: " .. m.why)
        done()
    elseif m.t == "rewound" then
        forget_moves()
        say_local("[88ccff]Taken back.")
        done()
    elseif m.t == "saved" then
        say_local("[88ccff]Game saved.")
        done()
    elseif m.t == "end" then
        local who = m.winner < 0 and "A draw" or (m.winner == PLAYER_SIDE and "You win" or "The AI wins")
        say_local("[ffff66]" .. who .. ": objectives " .. m.objectives[1] .. " - " .. m.objectives[2])
        show_prompt("Game over. " .. who .. ".")
        done()
    else
        done()
    end
end

-- ---------------------------------------------------------------- armies
local function plain(name)
    name = name or ""
    name = name:gsub("%[[^%]]*%]", "")                 -- colour and bold codes
    name = name:match("^[^\r\n]*") or name             -- first line
    name = name:gsub("%s+w/.*$", "")                   -- the importer adds " w/ <equipment>"
    return name:lower():gsub("^%s+", ""):gsub("%s+$", "")
end

local function army_tag(obj)
    for _, tag in ipairs(obj.getTags()) do
        if tag:sub(1, 17) == "OPRAFTTS_army_id_" then return tag end
    end
    return "none"
end

local function unit_tag(obj)
    for _, tag in ipairs(obj.getTags()) do
        if tag:sub(1, 17) == "OPRAFTTS_unit_id_" then return tag end
    end
    return nil
end

-- Matches the importer's units on the table to the referee's, by side, name and model count.
-- Army A is the one on the low-z half of the table (or beside it).
function read_armies()
    units, of_object = {}, {}
    for _, obj in ipairs(getObjects()) do              -- left from a game before
        if obj.hasTag(NEW_PIECE) then obj.destruct() end
    end
    local found = {}                                   -- unit tag -> {models, names, army, z, y}
    for _, obj in ipairs(getObjects()) do
        local tag = unit_tag(obj)
        if tag then
            local group = found[tag]
            if not group then
                local memo = {}
                pcall(function() memo = JSON.decode(obj.memo or "") or {} end)
                local name = plain(memo.unitName or obj.getName())
                -- A unit with a name of its own is "Jimmy (Grunt Leader)": both names count.
                group = {models = {}, names = {name}, army = army_tag(obj), z = 0, y = 1e9}
                local inner = name:match("%(([^()]+)%)%s*$")
                if inner then table.insert(group.names, (inner:gsub("^%s+", ""):gsub("%s+$", ""))) end
                found[tag] = group
            end
            table.insert(group.models, obj)
            local at = obj.getPosition()
            group.z = group.z + at.z
            group.y = math.min(group.y, at.y)
        end
    end
    local function named(group, name)
        for _, n in ipairs(group.names) do if n == plain(name) then return true end end
        return false
    end
    -- Whose army an imported army is: the side whose list names more of its units. Where
    -- the lists cannot tell (both sides play the same list), the low-z army is the player's.
    local armies = {}                                  -- army tag -> {score = {side 0, side 1}, z, n}
    for _, group in pairs(found) do
        local army = armies[group.army] or {score = {0, 0}, z = 0, n = 0}
        armies[group.army] = army
        army.z, army.n = army.z + group.z, army.n + #group.models
        for side = 0, 1 do
            for _, u in ipairs(setup.units) do
                if u.side == side and not u.from and (named(group, u.name) or (u.hero and named(group, u.hero))) then
                    army.score[side + 1] = army.score[side + 1] + 1
                    break
                end
            end
        end
    end
    local best = {}                                    -- side -> the army that fits it best
    for tag, army in pairs(armies) do
        local side = army.score[1] > army.score[2] and 0 or army.score[2] > army.score[1] and 1 or nil
        if side == nil and army.score[1] > 0 then side = (army.z / army.n) < CENTER.z and 0 or 1 end
        army.side = side
        if side and (not best[side] or army.score[side + 1] > armies[best[side]].score[side + 1]) then best[side] = tag end
    end
    local free, lowest = {}, 1e9
    for _, group in pairs(found) do
        group.side = best[armies[group.army].side or -1] == group.army and armies[group.army].side or nil
        if group.side then lowest = math.min(lowest, group.y) end
        table.insert(free, group)
    end
    -- The table's height is where the models stand, and the play area is turned so that the
    -- player's zone is on the side where the player's army waits.
    if lowest < 1e9 and not LAYOUT then SURFACE = lowest end      -- the Battle Sim table knows its own height
    local mine = best[PLAYER_SIDE] and armies[best[PLAYER_SIDE]]
    if mine then TURN = ((mine.z / mine.n) < CENTER.z) == (PLAYER_SIDE == 0) and 1 or -1 end

    -- The group for a unit: of its side, with one of the names, nearest in model count.
    local function take(side, names, count, most)
        local pick, pick_gap = nil, 1e9
        for k, group in ipairs(free) do
            local fits = false
            for _, name in ipairs(names) do fits = fits or named(group, name) end
            if group.side == side and fits and #group.models <= (most or 1e9) then
                local gap = math.abs(#group.models - count)
                if gap < pick_gap then pick, pick_gap = k, gap end
            end
        end
        return pick and table.remove(free, pick) or nil
    end
    local missing, uneven, listed = {}, {}, 0
    for _, u in ipairs(setup.units) do
        local entry = {models = {}, lost = {}, name = u.name, side = u.side, names = {}}
        -- The importer keeps a Hero and the unit it joined as one unit, named after either.
        -- Units that Spawn and Split bring come after all others. They are in no list, but
        -- may have been imported all the same; if not, they get pieces when they appear.
        local group = take(u.side, {u.name, u.hero}, u.models, u.from and u.models)
        if not u.from then listed = listed + 1 end
        if group then
            for _, obj in ipairs(group.models) do table.insert(entry.models, obj) end
            if u.hero and #entry.models < u.models then
                local rest = take(u.side, {named(group, u.name) and u.hero or u.name}, u.models - #entry.models, u.models - #entry.models)
                if rest then for _, obj in ipairs(rest.models) do table.insert(entry.models, obj) end end
            end
            if #entry.models ~= u.models and not u.from then table.insert(uneven, u.name .. " (" .. #entry.models .. " on the table, " .. u.models .. " in the list)") end
        elseif not u.from then
            table.insert(missing, u.name)
        end
        for _, obj in ipairs(entry.models) do
            of_object[obj.getGUID()] = u.id
            entry.names[obj.getGUID()] = obj.getName()
        end
        units[u.id] = entry
    end
    if #missing > 0 then
        say_local("[ff6666]No models found for: " .. table.concat(missing, ", "))
    else
        say_local("[88ff88]Armies read: " .. listed .. " units matched.")
    end
    if #uneven > 0 then say_local("[ffaa44]Other number of models than the list: " .. table.concat(uneven, "; ")) end
    local strays = 0
    for _, group in ipairs(free) do if group.side then strays = strays + 1 end end
    if strays > 0 then say_local("[ffaa44]" .. strays .. " imported units of these armies are not in the lists.") end
    draw_table()
end

-- ---------------------------------------------------------------- showing the state
local function formation(count, spacing)
    local per_row = math.max(1, math.ceil(math.sqrt(count * 1.6)))
    local rows = math.ceil(count / per_row)
    local spots = {}
    for k = 0, count - 1 do
        local row, col = math.floor(k / per_row), k % per_row
        local in_row = math.min(per_row, count - row * per_row)
        table.insert(spots, {x = (col - (in_row - 1) / 2) * spacing, z = ((rows - 1) / 2 - row) * spacing})
    end
    return spots
end

local function width_of(obj)
    local size = obj.getBoundsNormalized().size
    return math.max(0.9, math.min(6, math.max(size.x, size.z)))
end

function bs_nothing() end       -- a health label is a button that does nothing

-- The wounds a Tough unit has left, floating over its first model (the last one to go)
-- and readable from above: green, yellow under two thirds, red under one third.
local function show_health(entry, u, full, tough)
    for _, obj in ipairs(entry.lost) do
        for _, b in ipairs(obj.getButtons() or {}) do
            if b.click_function == "bs_nothing" then obj.removeButton(b.index) end
        end
    end
    for k, obj in ipairs(entry.models) do
        local mine = nil
        for _, b in ipairs(obj.getButtons() or {}) do
            if b.click_function == "bs_nothing" then mine = b.index end
        end
        if k > 1 or not tough then
            if mine then obj.removeButton(mine) end
        else
            local part = u.wounds / math.max(full, 1)
            local color = part > 0.66 and {0.4, 1, 0.4} or part > 0.33 and {1, 0.9, 0.2} or {1, 0.3, 0.3}
            local label = u.wounds .. "/" .. full
            if mine then
                obj.editButton({index = mine, label = label, font_color = color})
            else
                local scale = obj.getScale()
                local high = obj.getBoundsNormalized().size.y
                obj.createButton({
                    click_function = "bs_nothing", function_owner = Global, label = label,
                    position = {0, (high + 0.4) / math.max(scale.y, 0.01), 0}, rotation = {0, 180, 0},
                    scale = {1 / math.max(scale.x, 0.01), 1, 1 / math.max(scale.z, 0.01)},
                    width = 0, height = 0, font_size = 330, font_color = color,
                })
            end
        end
    end
end

local function status_text(u)
    local words = {}
    if u.shaken then table.insert(words, "[ff6666]Shaken[-]") end
    if u.fatigued then table.insert(words, "[ffaa44]Fatigued[-]") end
    if u.done then table.insert(words, "[aaaaaa]Activated[-]") end
    return table.concat(words, " ")
end

-- Things worth a moment of attention: a new round, an objective changing hands, a unit
-- that was just hurt (its models flash red).
local function show_events()
    if state.round ~= shown.round and state.round <= setup.rounds then
        if shown.round ~= 0 or state.round > 1 then broadcastToAll("Round " .. state.round .. " of " .. setup.rounds, {1, 0.9, 0.3}) end
        shown.round = state.round
    end
    for k, owner in ipairs(state.owner) do
        local before = shown.owner[k]
        if before ~= nil and before ~= owner then
            if owner == PLAYER_SIDE then broadcastToAll("You take objective " .. k, {0.4, 0.7, 1})
            elseif owner >= 0 then broadcastToAll("The AI takes objective " .. k, {1, 0.45, 0.35})
            else broadcastToAll("Objective " .. k .. " is held by no one", {0.85, 0.85, 0.85}) end
        end
        shown.owner[k] = owner
    end
    for _, u in ipairs(state.units) do
        local before, entry = shown.wounds[u.id], units[u.id]
        if before and u.wounds < before and entry then
            for _, obj in ipairs(entry.models) do obj.highlightOn({1, 0.1, 0.1}, 2) end
        end
        shown.wounds[u.id] = u.wounds
    end
end

-- A unit that Spawn or Split just put on the table has no models: pawns in its side's
-- color stand in for them. Calls `done` once they are there.
local function make_pieces(done)
    local wanted, made = 0, 0
    for _, u in ipairs(state.units) do
        local entry, info = units[u.id], setup.units[u.id + 1]
        if entry and info and info.from and u.where == "table" then
            local wide = info.wounds >= 3 * info.models and 1.7 or 1.2
            for k = #entry.models + #entry.lost + 1, u.models do
                wanted = wanted + 1
                local at = world(u.x, u.y, 1)
                at.x = at.x + (k - (u.models + 1) / 2) * 0.5
                spawnObject({
                    type = "Chess_Pawn", position = at, rotation = {x = 0, y = 0, z = 0},
                    callback_function = function(o)
                        local size, scale = o.getBoundsNormalized().size, o.getScale()
                        local grow = wide / math.max(size.x, size.z, 0.01)
                        o.setScale({x = scale.x * grow, y = scale.y * grow, z = scale.z * grow})
                        o.setColorTint(entry.side == PLAYER_SIDE and {0.3, 0.6, 1} or {1, 0.4, 0.3})
                        o.setName(info.name)
                        o.addTag(NEW_PIECE)
                        entry.names[o.getGUID()] = info.name
                        of_object[o.getGUID()] = u.id
                        table.insert(entry.models, o)
                        made = made + 1
                    end,
                })
            end
        end
    end
    if made == wanted then done() return end
    Wait.condition(done, function() return made == wanted end, 5, done)
end

function show_state(done)
    make_pieces(function() place_models(done) end)
end

function place_models(done)
    local moved = false
    show_events()
    for _, u in ipairs(state.units) do
        local entry = units[u.id]
        if entry then
            -- Casualties leave from the end of the list; an undo brings them back.
            while #entry.models > u.models and #entry.models > 0 do
                local obj = table.remove(entry.models)
                table.insert(entry.lost, obj)
                local row, column = (#entry.lost - 1) % 12, math.min(3, math.floor((#entry.lost - 1) / 12))
                obj.setPositionSmooth({x = CENTER.x + GRAVEYARD.x + (u.id % 6) * 2 + column * 2, y = SURFACE + 1,
                    z = CENTER.z + GRAVEYARD.z - 20 + (row + 1) * 1.5 + entry.side * 22}, false, true)
                moved = true
            end
            while #entry.models < u.models and #entry.lost > 0 do
                table.insert(entry.models, table.remove(entry.lost))
            end
            if u.where == "table" and #entry.models > 0 then
                local spacing = 0
                for _, obj in ipairs(entry.models) do spacing = math.max(spacing, width_of(obj)) end
                local spots = formation(#entry.models, spacing + 0.15)
                local middle = world(u.x, u.y, 0.3)
                local ahead = (entry.side == 0 and 1 or -1) * TURN      -- towards the enemy's edge
                local facing = ahead == 1 and 0 or 180
                for k, obj in ipairs(entry.models) do
                    local to = {x = middle.x + spots[k].x, y = middle.y, z = middle.z + ahead * spots[k].z}
                    local at = obj.getPosition()
                    if math.abs(at.x - to.x) + math.abs(at.z - to.z) > 0.15 then
                        obj.setPositionSmooth(to, false, false)
                        obj.setRotationSmooth({x = 0, y = facing, z = 0}, false, false)
                        moved = true
                    end
                end
            end
            local first = setup.units[u.id + 1]
            local full = first and first.wounds or u.wounds
            local tough = first ~= nil and first.wounds > first.models       -- some model takes more than one wound
            local ok, problem = pcall(show_health, entry, u, full, tough)
            if not ok and not shown.health_problem then
                shown.health_problem = true
                say_local("[ffaa44]Health numbers could not be shown: " .. tostring(problem))
            end
            local extra = status_text(u)
            if tough then
                extra = "[66ff66]Wounds left: " .. u.wounds .. " of " .. full .. "[-]" .. (extra ~= "" and (" " .. extra) or "")
            end
            for _, obj in ipairs(entry.models) do
                local name = entry.names[obj.getGUID()] or obj.getName()
                obj.setName(extra ~= "" and (name .. "\n" .. extra) or name)
            end
        end
    end
    Wait.time(done, moved and 1.2 or 0.05)
end

function show_banner()
    if not state or not setup then return end
    local held = {0, 0}
    for _, owner in ipairs(state.owner) do
        if owner >= 0 then held[owner + 1] = held[owner + 1] + 1 end
    end
    local round = math.min(state.round, setup.rounds)
    UI.setValue("bs_banner", "Round " .. round .. " of " .. setup.rounds .. "   Objectives: you " .. held[PLAYER_SIDE + 1] ..
        ", AI " .. held[2 - PLAYER_SIDE] .. " of " .. #state.owner)
    draw_table()
end

-- ---------------------------------------------------------------- drawing
local function rectangle(x0, y0, x1, y1, color, thickness)
    local a, b, c, d = world(x0, y0, 0.06), world(x1, y0, 0.06), world(x1, y1, 0.06), world(x0, y1, 0.06)
    return {points = {a, b, c, d, a}, color = color, thickness = thickness or 0.1}
end

local function circle(x, y, radius, color, thickness)
    local points = {}
    for k = 0, 24 do
        local angle = k * math.pi / 12
        table.insert(points, world(x + radius * math.cos(angle), y + radius * math.sin(angle), 0.06))
    end
    return {points = points, color = color, thickness = thickness or 0.1}
end

local preview = nil            -- a line for the move or target being chosen

function draw_table()
    if not setup then return end
    local lines = {rectangle(0, 0, setup.width, setup.depth, {1, 1, 1}, 0.08)}
    table.insert(lines, {points = {world(0, setup.zone, 0.06), world(setup.width, setup.zone, 0.06)}, color = {0.5, 0.5, 1}, thickness = 0.05})
    table.insert(lines, {points = {world(0, setup.depth - setup.zone, 0.06), world(setup.width, setup.depth - setup.zone, 0.06)}, color = {1, 0.5, 0.5}, thickness = 0.05})
    for _, t in ipairs(setup.terrain) do
        -- sight blockers grey, cover green, difficult yellow, dangerous red; the worst effect wins the colour
        local color = {0.6, 0.6, 0.6}
        if t.cover then color = {0.3, 0.8, 0.3} end
        if t.difficult then color = {0.9, 0.8, 0.2} end
        if t.dangerous then color = {1, 0.2, 0.2} end
        table.insert(lines, rectangle(t.x0, t.y0, t.x1, t.y1, color, t.sight and 0.25 or 0.1))
    end
    for k, o in ipairs(setup.objectives) do
        local owner = state and state.owner[k] or -1
        local color = owner < 0 and {1, 1, 1} or (owner == PLAYER_SIDE and {0.3, 0.6, 1} or {1, 0.3, 0.3})
        table.insert(lines, circle(o[1], o[2], 3, color, 0.12))
        table.insert(lines, circle(o[1], o[2], 0.5, color, 0.2))
    end
    for _, line in ipairs(arrows) do table.insert(lines, line) end
    if preview then table.insert(lines, preview) end
    Global.setVectorLines(lines)
end

-- ---------------------------------------------------------------- the action card and arrows
-- A card at the top of the screen says who is doing what to whom and what the dice are
-- for; arrows on the table show the moves and the attacks of the unit that is acting.
local SIDE_COLOR = {[true] = "#66aaff", [false] = "#ff7766"}        -- yours, the AI's

local function is_mine(id) return units[id] ~= nil and units[id].side == PLAYER_SIDE end
local function owned(id)
    local name = units[id] and units[id].name or ("unit " .. id)
    return (is_mine(id) and "your " or "the AI's ") .. name
end

-- An arrow on the table from one spot to another, in inches, as lines for setVectorLines.
local function arrow(x0, y0, x1, y1, color, thickness)
    local dx, dy = x1 - x0, y1 - y0
    local long = math.sqrt(dx * dx + dy * dy)
    if long < 0.5 then return {} end
    dx, dy = dx / long, dy / long
    local head = math.min(2.5, long / 2)
    local bx, by = x1 - dx * head, y1 - dy * head
    return {
        {points = {world(x0, y0, 0.12), world(x1, y1, 0.12)}, color = color, thickness = thickness},
        {points = {world(bx - dy * head / 2, by + dx * head / 2, 0.12), world(x1, y1, 0.12), world(bx + dy * head / 2, by - dx * head / 2, 0.12)},
         color = color, thickness = thickness},
    }
end

local function spot_of(id)
    for _, u in ipairs(state and state.units or {}) do
        if u.id == id and u.where == "table" then return u.x, u.y, u.radius or 1 end
    end
    return nil
end

local function add_arrow(x0, y0, x1, y1, color, thickness)
    for _, line in ipairs(arrow(x0, y0, x1, y1, color, thickness)) do table.insert(arrows, line) end
end

local function show_card(title, mine)
    UI.setAttribute("bs_card", "active", "true")
    UI.setAttribute("bs_card_title", "color", SIDE_COLOR[mine])
    UI.setValue("bs_card_title", title)
end

function hide_card()
    acting = nil
    arrows = {}
    UI.setAttribute("bs_card", "active", "false")
end

-- Called with every new state: an arrow for each unit that moved while a unit is acting.
function note_moves()
    for _, u in ipairs(state.units) do
        local before = stood[u.id]
        if u.where ~= "table" then
            stood[u.id] = nil
        else
            if before and acting and (before.x - u.x) ^ 2 + (before.y - u.y) ^ 2 > 1 then
                add_arrow(before.x, before.y, u.x, u.y, is_mine(u.id) and {0.3, 0.7, 1} or {1, 0.55, 0.2}, 0.18)
            end
            stood[u.id] = {x = u.x, y = u.y}
        end
    end
end

-- After a step is taken back the units jump: no arrows for that.
function forget_moves()
    stood, arrows = {}, {}
    shown.wounds, shown.owner, shown.round = {}, {}, state and state.round or 0
    hide_card()
end

local VERBS = {
    shoot = "shoots at %s", fight = "attacks %s in melee", strike_back = "strikes back at %s",
    morale = "takes a morale test", cast = "casts a spell", dangerous = "tests for dangerous terrain", activate = "activates",
}

function show_act(m)
    acting = m
    local mine = is_mine(m.unit)
    local name = units[m.unit] and units[m.unit].name or ("unit " .. m.unit)
    if m.what == "activate" then arrows = {} end
    show_card((mine and "YOUR " or "THE AI'S ") .. name:upper(), mine)
    UI.setValue("bs_card_action", string.format(VERBS[m.what] or m.what, m.foe >= 0 and owned(m.foe) or ""))
    if m.what == "activate" then
        local side_of, waiting, shaken = {}, 0, false
        for _, u in ipairs(setup.units) do side_of[u.id] = u.side end
        for _, u in ipairs(state and state.units or {}) do
            if u.id == m.unit then shaken = u.shaken end
            if side_of[u.id] == PLAYER_SIDE and u.id ~= m.unit and not u.done and (u.where == "table" or u.where == "reserve") then
                waiting = waiting + 1
            end
        end
        -- A Shaken unit can only stand still to recover: say so, as nothing else is asked. Aircraft still move.
        if shaken then UI.setValue("bs_card_action", "is Shaken: it spends this activation recovering" ..
            (units[m.unit] and units[m.unit].aircraft and ", but still flies on" or "")) end
        -- The AI going several times in a row looks like skipped turns unless the reason is told.
        if not mine and waiting == 0 and shown.alone ~= state.round then
            shown.alone = state.round
            broadcastToAll("All your units have activated this round: the AI now activates the rest of its units", {1, 0.8, 0.4})
            say_local("[ffcc66]All your units have activated this round: the AI now activates the rest of its units.")
        end
    end
    UI.setValue("bs_card_dice", "")
    UI.setValue("bs_card_result", "")
    if units[m.unit] then highlight({m.unit}, mine and {0.3, 0.6, 1} or {1, 0.4, 0.3}) end
    local ax, ay, ar = spot_of(m.unit)
    if ax and m.what == "activate" then
        table.insert(arrows, circle(ax, ay, ar + 0.6, mine and {0.3, 0.7, 1} or {1, 0.55, 0.2}, 0.2))
    end
    if m.foe >= 0 then
        local bx, by, br = spot_of(m.foe)
        if bx then table.insert(arrows, circle(bx, by, br + 0.6, {1, 0.2, 0.2}, 0.2)) end
        if ax and bx then
            -- From edge to edge of the two units, so that the arrow is not hidden under the models.
            local far = math.sqrt((bx - ax) ^ 2 + (by - ay) ^ 2)
            local ux, uy = (bx - ax) / math.max(far, 0.01), (by - ay) / math.max(far, 0.01)
            local from, to = math.min(ar, far / 3), math.min(br, far / 3)
            add_arrow(ax + ux * from, ay + uy * from, bx - ux * to, by - uy * to,
                m.what == "shoot" and {1, 0.85, 0.1} or {1, 0.2, 0.2}, 0.25)
        end
        if units[m.foe] then highlight({m.foe}, {1, 0.2, 0.2}) end
    end
    draw_table()
end

-- Who rolls and what for, on the card. Returns the words for the chat as well.
local function card_dice(m)
    local who = nil
    if m.unit then
        who = owned(m.unit)
    elseif acting and not m.rule then
        local id = m.why == "block" and acting.foe >= 0 and acting.foe or acting.unit
        who = owned(id)
    end
    local what = m.why == "hit" and ("to hit, needing " .. m.need .. "+") or m.why == "block" and ("to block, needing " .. m.need .. "+")
        or m.why == "test" and ("needing " .. m.need .. "+") or ""
    local text = (who and (who:sub(1, 1):upper() .. who:sub(2)) or "Rolling") .. (who and (m.n == 1 and " roll 1 die " or " roll " .. m.n .. " dice ") or
        (m.n == 1 and " 1 die " or " " .. m.n .. " dice ")) .. what
    -- In a string of single dice: which of them this is.
    local nth = m.of and " (die " .. m.die .. " of " .. m.of .. ")" or ""
    if m.rule and m.why ~= "hit" and m.why ~= "block" then
        -- A rule: "The AI's Bug Riders Regeneration: roll 1 die, 5+ ignores the wound".
        local does = m.does:gsub("army ([AB])", function(letter) return (letter == "A") == (PLAYER_SIDE == 0) and "you" or "the AI" end)
        text = (who and (who:sub(1, 1):upper() .. who:sub(2) .. " ") or "") .. m.rule .. ": roll " .. (m.n == 1 and "1 die, " or m.n .. " dice, ") ..
            (m.need > 0 and ((m.n > 1 and "each " or "") .. m.need .. "+ ") or "") .. does .. nth
    elseif m.rule and m.why == "hit" then
        text = text .. nth .. "; " .. m.rule .. ": " .. m.does
    elseif m.rule and not m.weapon then
        text = "Against " .. m.rule .. "\n" .. text
    end
    if m.weapon then
        -- Which weapon the dice are for: "With 4x plas-blob rifle (24", A2, AP(2))".
        local count = (m.carried or 1) > 1 and (m.carried .. "x ") or ""
        text = (m.why == "block" and "Against " or "With ") .. count .. m.weapon .. " (" .. (m.profile or "") .. ")\n" .. text
    end
    dice_text = text
    if acting then UI.setValue("bs_card_dice", text) end
    return text
end

local function card_rolled(m, faces, hits)
    if not acting then return end
    local outcome = table.concat(faces, " ", 1, math.min(#faces, 30)) .. (#faces > 30 and " ..." or "")
    if m.need > 0 then
        local word = m.why == "hit" and " hit" or m.why == "block" and " blocked" or " passed"
        if m.n == 1 and m.why ~= "hit" and m.why ~= "block" then outcome = outcome .. ":  " .. (hits == 1 and "passed" or "failed")
        else outcome = outcome .. ":  " .. hits .. " of " .. m.n .. word end
    end
    UI.setValue("bs_card_dice", dice_text .. "\n" .. outcome)
end

-- "A3 Spotters" in the referee's words is "your Spotters" for the player.
function friendly(text)
    local function owner(letter) return (letter == "A") == (PLAYER_SIDE == 0) and "your " or "the AI's " end
    text = text:gsub("^([AB])%d+ ", owner)
    text = text:gsub(" ([AB])%d+ ", function(letter) return " " .. owner(letter) end)
    return (text:gsub("^%l", string.upper))
end

function card_result(text)
    if acting then UI.setValue("bs_card_result", friendly(text)) end
end

-- ---------------------------------------------------------------- dice
-- How a die is turned when it is dropped: one of its six faces up, each as likely as the
-- other, and turned any way around. (Quarter turns picked freely about two axes put two of
-- the faces up twice as often as the other four.)
local FACE_UP = {{0, 0}, {0, 90}, {0, 180}, {0, 270}, {90, 0}, {270, 0}}
function die_rotation()
    local up = FACE_UP[math.random(1, 6)]
    return {x = up[1], y = math.random(0, 359), z = up[2]}
end

function roll_dice(m, done)
    local faces, left = {}, m.n
    say_local("[cccccc]" .. card_dice(m):gsub("\n", ": "))
    local function throw()
        local count = math.min(left, MAX_DICE)
        local dice, ready = {}, 0
        for k = 1, count do
            local row, col = math.floor((k - 1) / 8), (k - 1) % 8
            spawnObject({
                type = "Die_6",
                position = {x = CENTER.x + DICE_AT.x + (col - 3.5) * 1.3, y = SURFACE + 3 + row * 0.2, z = CENTER.z + TURN * (DICE_AT.z - row * 1.3)},
                rotation = die_rotation(),
                callback_function = function(die)
                    table.insert(dice, die)
                    -- A tumble for the eye, a moment after the die exists. The roll is fair
                    -- with or without it: the die was dropped with a face picked evenly.
                    Wait.time(function()
                        pcall(function() die.roll() end)
                        ready = ready + 1
                    end, 0.2)
                end,
            })
        end
        local thrown = os.time()
        local function read()
            for _, die in ipairs(dice) do
                local value = die.getValue()
                if type(value) ~= "number" or value < 1 or value > 6 then value = math.random(1, 6) end
                table.insert(faces, value)
            end
            left = left - count
            Wait.time(function()
                for _, die in ipairs(dice) do if die and not die.isDestroyed() then die.destruct() end end
                if left > 0 then throw() return end
                local hits = 0
                for _, value in ipairs(faces) do if m.need > 0 and value >= m.need then hits = hits + 1 end end
                if m.need > 0 then say_local("[cccccc]  " .. table.concat(faces, " ") .. "   (" .. hits .. " of " .. m.n .. ")")
                else say_local("[cccccc]  " .. table.concat(faces, " ")) end
                card_rolled(m, faces, hits)
                answer_dice(faces)
                done()
            end, 1.0)
        end
        Wait.condition(read, function()
            if ready < count or os.time() - thrown < 1 then return false end
            for _, die in ipairs(dice) do if not die.resting then return false end end
            return true
        end, 12, read)
    end
    throw()
end

function answer_dice(faces)
    WebRequest.get(BRIDGE .. "/answer?line=" .. encode("dice " .. table.concat(faces, " ")), function(r)
        if r.is_error then say_local("[ff6666]Could not send the dice: " .. tostring(r.error)) end
    end)
end

-- ---------------------------------------------------------------- questions
local function unit_name(id)
    return units[id] and units[id].name or ("unit " .. id)
end

NONE_LABEL = {load = "Nobody else", redeploy = "No more", activate_again = "No", coordinate = "Nobody", arrive = "Wait", ["return"] = "Wait", vanguard = "Leave it there", spawn = "Not now", split = "No new unit"}

function ask(m)
    question = m
    choice = {}
    preview = nil
    draw_table()
    UI.setAttribute("bs_orders", "active", m.what == "order" and "true" or "false")
    UI.setAttribute("bs_apply", "active", (m.what == "order" or m.what == "targets") and "true" or "false")
    local yes_no = m.what == "ambush" or m.what == "scout" or m.what == "strike_back" or m.what == "leave" or m.what == "withdraw"
    local optional = m.what == "load" or m.what == "redeploy" or m.what == "activate_again" or m.what == "coordinate"
        or m.what == "arrive" or m.what == "return" or m.what == "vanguard" or m.what == "spawn" or m.what == "split"
    UI.setAttribute("bs_yes", "active", yes_no and "true" or "false")
    UI.setAttribute("bs_no", "active", yes_no and "true" or "false")
    UI.setAttribute("bs_none", "active", (m.what == "targets" or optional) and "true" or "false")
    UI.setAttribute("bs_none", "text", NONE_LABEL[m.what] or "No shooting")
    for _, other in ipairs({"bs_hold", "bs_rush", "bs_charge"}) do UI.setAttribute(other, "active", m.aircraft and "false" or "true") end
    UI.setAttribute("bs_stay", "active", (m.what == "order" and m.carried) and "true" or "false")
    UI.setAttribute("bs_cast", "active", (m.what == "order" and m.cast) and "true" or "false")
    UI.setAttribute("bs_board", "active", (m.what == "order" and m.board and #m.board > 0) and "true" or "false")
    if m.what == "deploy_unit" or m.what == "activate_unit" then hide_card() draw_table() end
    if m.what == "deploy_unit" then
        show_prompt("Deployment: ping (Tab) one of your units to place it.")
        highlight(m.units, {0.3, 0.6, 1})
    elseif m.what == "deploy_spot" then
        show_prompt("Ping the spot where " .. unit_name(m.unit) .. " deploys (within " .. m.depth .. '" of your edge).')
        highlight({m.unit}, {1, 1, 0.3})
    elseif m.what == "activate_unit" then
        local late = {}
        for _, id in ipairs(m.delay or {}) do table.insert(late, unit_name(id)) end
        show_prompt("Your activation: ping (Tab) the unit to activate." ..
            (#late > 0 and " Or press Wait to pass with the Delayed Action of " .. late[1] .. "." or ""))
        if #late > 0 then
            UI.setAttribute("bs_none", "active", "true")
            UI.setAttribute("bs_none", "text", "Wait")
        end
        highlight(m.units, {0.3, 0.6, 1})
    elseif m.what == "order" then
        if m.aircraft then show_prompt(unit_name(m.unit) .. ": Aircraft may only Advance, in a straight line of up to " .. m.reach[1] .. '" over everything. Press Advance.')
        else show_prompt(unit_name(m.unit) .. ": pick an action. Advance " .. m.reach[1] .. '", Rush ' .. m.reach[2] .. '", Charge ' .. m.reach[3] .. '".') end
        highlight({m.unit}, {1, 1, 0.3})
    elseif m.what == "targets" then
        local names = {}
        for _, id in ipairs(m.units) do table.insert(names, unit_name(id)) end
        show_prompt(unit_name(m.unit) .. " shoots: ping the target, then Apply. In reach: " .. table.concat(names, ", ") .. ".")
        highlight(m.units, {1, 0.3, 0.3})
    elseif m.what == "ambush" or m.what == "scout" then
        show_prompt("Set " .. unit_name(m.unit) .. " aside to " .. (m.what == "ambush" and "Ambush?" or "Scout?"))
        highlight({m.unit}, {1, 1, 0.3})
    elseif m.what == "strike_back" then
        show_prompt("Does " .. unit_name(m.unit) .. " strike back at " .. unit_name(m.foe) .. "? It gets Fatigued if it does.")
        highlight({m.unit}, {1, 1, 0.3})
    elseif m.what == "leave" then
        show_prompt("Ambush Re-Deployment: does " .. unit_name(m.unit) .. " leave the table? It comes back from Ambush next round.")
        highlight({m.unit}, {1, 1, 0.3})
    elseif m.what == "withdraw" then
        show_prompt("Reinforcement: take " .. unit_name(m.unit) .. " off the table? A fresh copy comes in next round.")
        highlight({m.unit}, {1, 1, 0.3})
    elseif m.what == "coordinate" then
        show_prompt("Coordinate: ping a unit within 12\" of " .. unit_name(m.unit) .. " to activate now, or press Nobody.")
        highlight(m.units, {0.3, 0.6, 1})
    elseif m.what == "load" then
        show_prompt("Ping a unit that starts inside " .. unit_name(m.unit) .. ", or press Nobody else.")
        highlight(m.units, {0.3, 0.6, 1})
    elseif m.what == "redeploy" then
        show_prompt("Re-Deployment: ping a unit to deploy again, or press No more.")
        highlight(m.units, {0.3, 0.6, 1})
    elseif m.what == "activate_again" then
        show_prompt("Ping a unit to activate a second time, or press No.")
        highlight(m.units, {0.3, 0.6, 1})
    elseif m.what == "arrive" or m.what == "return" then
        show_prompt("Ping where " .. unit_name(m.unit) .. (m.what == "arrive" and " arrives from Ambush" or ' returns, within 9" of a table edge') .. ", or press Wait.")
        highlight({m.unit}, {1, 1, 0.3})
    elseif m.what == "vanguard" then
        show_prompt("Vanguard: ping where " .. unit_name(m.unit) .. ' goes, within 9", or press Leave it there.')
        highlight({m.unit}, {1, 1, 0.3})
    elseif m.what == "spawn" or m.what == "split" then
        local by = setup.units[m.unit + 1].from
        preview = circle(m.at[1], m.at[2], m.reach[2], {0.3, 1, 0.3}, 0.15)
        draw_table()
        show_prompt((m.what == "spawn" and "Spawn: " or "Split: ") .. unit_name(by) .. " brings a new unit of " .. unit_name(m.unit)
            .. ". Ping where it goes: its middle is placed inside the green circle. Or press " .. NONE_LABEL[m.what] .. ".")
        highlight({by}, {1, 1, 0.3})
    end
end

function highlight(ids, color)
    for _, id in ipairs(ids) do
        local entry = units[id]
        if entry then for _, obj in ipairs(entry.models) do obj.highlightOn(color, 4) end end
    end
end

local function contains(list, value)
    for _, v in ipairs(list or {}) do if v == value then return true end end
    return false
end

-- The unit a ping means: the object pinged, or the closest model within 2".
local function unit_at(position, object)
    if object and of_object[object.getGUID()] then return of_object[object.getGUID()] end
    local best, best_d = nil, 4
    for id, entry in pairs(units) do
        for _, obj in ipairs(entry.models) do
            local p = obj.getPosition()
            local d = (p.x - position.x) ^ 2 + (p.z - position.z) ^ 2
            if d < best_d then best, best_d = id, d end
        end
    end
    return best
end

local function unit_middle(id)
    for _, u in ipairs(state and state.units or {}) do
        if u.id == id and u.where == "table" then return u.x, u.y end
    end
    return nil
end

function onPlayerPing(player, position, object)
    if not question then return end
    local q = question
    local id = unit_at(position, object)
    local x, y = inches(position)
    if q.what == "deploy_unit" or q.what == "activate_unit" or q.what == "load" or q.what == "redeploy" or q.what == "activate_again"
        or q.what == "coordinate" then
        if id and contains(q.units, id) then answer("unit " .. id)
        else say_local("[ffaa44]Ping one of the highlighted units.") highlight(q.units, {0.3, 0.6, 1}) end
    elseif q.what == "deploy_spot" or q.what == "arrive" or q.what == "return" or q.what == "vanguard" or q.what == "spawn" or q.what == "split" then
        answer(string.format("at %.2f %.2f", x, y))
        preview = nil
        draw_table()
    elseif q.what == "order" then
        if choice.action == "board" then
            if id and contains(q.board, id) then
                choice.transport = id
                show_prompt("Get into " .. unit_name(id) .. "? Press Apply.")
            else say_local("[ffaa44]Ping a transport in reach.") highlight(q.board, {0.3, 0.6, 1}) end
        elseif choice.action == "charge" then
            if id and units[id] and units[id].side ~= PLAYER_SIDE then
                choice.foe = id
                local fx, fy = unit_middle(q.unit)
                local tx, ty = unit_middle(id)
                if fx and tx then preview = {points = {world(fx, fy, 0.1), world(tx, ty, 0.1)}, color = {1, 0.3, 0.3}, thickness = 0.15} end
                draw_table()
                show_prompt("Charge " .. unit_name(id) .. "? Press Apply.")
            else say_local("[ffaa44]Ping an enemy unit to charge.") end
        elseif choice.action == "advance" or choice.action == "rush" or (choice.action == "hold" and (q.free or 0) > 0) then
            choice.x, choice.y = x, y
            local fx, fy = unit_middle(q.unit)
            if fx then
                local far = math.sqrt((x - fx) ^ 2 + (y - fy) ^ 2)
                preview = {points = {world(fx, fy, 0.1), world(x, y, 0.1)}, color = {0.3, 1, 0.3}, thickness = 0.15}
                local most = choice.action == "hold" and q.free or q.reach[choice.action == "rush" and 2 or 1]
                show_prompt(string.format('%s %.1f" towards that spot? Press %s.', choice.action == "rush" and "Rush" or choice.action == "hold" and "Move freely" or "Advance",
                    math.min(far, most), choice.action == "hold" and "Apply" or "Move here"))
            end
            draw_table()
        else
            say_local("[ffaa44]Pick an action first.")
        end
    elseif q.what == "targets" then
        if id and contains(q.units, id) then
            if not choice.first or choice.first == id then choice.first = id
            else choice.second = id end
            show_prompt("Shoot " .. unit_name(choice.first) .. (choice.second and (" and " .. unit_name(choice.second)) or "") .. "? Press Apply.")
            highlight({choice.first, choice.second}, {1, 0.3, 0.3})
        else say_local("[ffaa44]That unit can't be shot at. Ping a highlighted one.") highlight(q.units, {1, 0.3, 0.3}) end
    end
end

-- Buttons.
function bs_action(player, value, id)
    if not question or question.what ~= "order" then return end
    local action = id:gsub("bs_", "")
    choice = {action = action}
    preview = nil
    draw_table()
    if action == "cast" then answer("cast") return end
    if action == "hold" then show_prompt("Hold with " .. unit_name(question.unit) .. "? Press Apply."
        .. ((question.free or 0) > 0 and (" It may move " .. question.free .. '" first: ping a spot.') or ""))
    elseif action == "board" then show_prompt("Ping the transport to get into, then Apply.") highlight(question.board, {0.3, 0.6, 1})
    elseif action == "charge" then show_prompt("Charge: ping the enemy unit, then Apply.")
    elseif action == "stay" then show_prompt("Stay inside the transport? Press Apply.")
    else show_prompt((action == "rush" and "Rush" or "Advance") .. ": ping the spot to move to, then Move here.") end
    UI.setAttribute("bs_apply", "text", (action == "advance" or action == "rush") and "Move here" or "Apply")
end

function bs_apply_clicked()
    if not question then return end
    local q = question
    if q.what == "order" then
        if choice.action == "hold" then answer(choice.x and string.format("hold %.2f %.2f", choice.x, choice.y) or "hold")
        elseif choice.action == "board" and choice.transport then answer("board " .. choice.transport)
        elseif choice.action == "stay" then answer("stay")
        elseif choice.action == "charge" and choice.foe then answer("charge " .. choice.foe)
        elseif (choice.action == "advance" or choice.action == "rush") and choice.x then
            answer(string.format("%s %.2f %.2f", choice.action, choice.x, choice.y))
        else say_local("[ffaa44]Pick an action and its target first.") return end
    elseif q.what == "targets" then
        if not choice.first then say_local("[ffaa44]Ping a target first, or press No shooting.") return end
        answer("shoot " .. choice.first .. (choice.second and (" " .. choice.second) or ""))
    end
    preview = nil
    draw_table()
end

function bs_none_clicked()
    if not question then return end
    if question.what == "targets" then answer("shoot none")
    elseif question.what == "activate_unit" and question.delay and question.delay[1] then answer("delay " .. question.delay[1])
    elseif NONE_LABEL[question.what] then answer("none") end
    preview = nil
    draw_table()
end

function bs_yes_clicked()
    if question then answer("yes") end
end

function bs_no_clicked()
    if question then answer("no") end
end

function bs_undo_clicked()
    if not connected then return end
    WebRequest.get(BRIDGE .. "/answer?line=undo", function() end)
end

function bs_save_clicked()
    if not connected then return end
    WebRequest.get(BRIDGE .. "/answer?line=" .. encode("save battle_sim_game.save"), function() end)
end

function bs_explain_clicked()
    say_local("[88ccff]Last actions:")
    for k = math.max(1, #log_lines - 11), #log_lines do printToAll("  " .. log_lines[k], {0.8, 0.9, 1}) end
end

-- ---------------------------------------------------------------- the panel
function say_local(text)
    text = friendly(text)
    printToAll(text, {1, 1, 1})
    table.insert(log_lines, (text:gsub("%[[0-9a-fA-F]+%]", ""):gsub("%[%-%]", "")))
    while #log_lines > 200 do table.remove(log_lines, 1) end
    local shown = {}
    for k = math.max(1, #log_lines - 5), #log_lines do table.insert(shown, log_lines[k]) end
    UI.setValue("bs_log", table.concat(shown, "\n"))
end

function show_prompt(text)
    UI.setValue("bs_prompt", text)
end

function set_status(on, why)
    UI.setAttribute("bs_status", "color", on and "#44dd44" or "#dd4444")
    UI.setValue("bs_status", on and "Connected" or ("Not connected (" .. (why or "no answer") .. ") [script " .. VERSION .. "]"))
end

PANEL = [[
<Panel id="bs_panel" rectAlignment="LowerRight" width="460" height="350" offsetXY="-10 60" color="#000000cc" padding="8 8 8 8">
  <VerticalLayout spacing="4" childForceExpandHeight="false">
    <Text id="bs_status" fontSize="12" color="#dd4444" alignment="MiddleLeft" preferredHeight="46">The script has not started yet</Text>
    <Text id="bs_banner" fontSize="15" color="#ffffff" fontStyle="Bold" alignment="MiddleLeft" preferredHeight="22"></Text>
    <Text id="bs_prompt" fontSize="15" color="#ffee88" alignment="MiddleLeft" preferredHeight="44"></Text>
    <HorizontalLayout id="bs_orders" active="false" spacing="4" preferredHeight="32">
      <Button id="bs_hold" onClick="bs_action">Hold</Button>
      <Button id="bs_advance" onClick="bs_action">Advance</Button>
      <Button id="bs_rush" onClick="bs_action">Rush</Button>
      <Button id="bs_charge" onClick="bs_action">Charge</Button>
      <Button id="bs_stay" active="false" onClick="bs_action">Stay inside</Button>
      <Button id="bs_board" active="false" onClick="bs_action">Get in</Button>
      <Button id="bs_cast" active="false" onClick="bs_action">Cast and pick first</Button>
    </HorizontalLayout>
    <HorizontalLayout spacing="4" preferredHeight="32">
      <Button id="bs_apply" active="false" onClick="bs_apply_clicked" color="#88dd88">Apply</Button>
      <Button id="bs_none" active="false" onClick="bs_none_clicked">No shooting</Button>
      <Button id="bs_yes" active="false" onClick="bs_yes_clicked" color="#88dd88">Yes</Button>
      <Button id="bs_no" active="false" onClick="bs_no_clicked">No</Button>
      <Button id="bs_explain" onClick="bs_explain_clicked">Explain</Button>
      <Button id="bs_undo" onClick="bs_undo_clicked">Undo</Button>
      <Button id="bs_save" onClick="bs_save_clicked">Save</Button>
    </HorizontalLayout>
    <Text id="bs_log" fontSize="12" color="#dddddd" alignment="UpperLeft" preferredHeight="120"></Text>
  </VerticalLayout>
</Panel>
<Panel id="bs_card" active="false" rectAlignment="UpperCenter" width="680" height="195" offsetXY="0 -80" color="#000000dd" padding="12 12 8 8">
  <VerticalLayout spacing="2" childForceExpandHeight="false">
    <Text id="bs_card_title" fontSize="20" fontStyle="Bold" color="#ffffff" alignment="MiddleCenter" preferredHeight="28"></Text>
    <Text id="bs_card_action" fontSize="17" color="#ffee88" alignment="MiddleCenter" preferredHeight="24"></Text>
    <Text id="bs_card_dice" fontSize="15" color="#dddddd" alignment="MiddleCenter" preferredHeight="66"></Text>
    <Text id="bs_card_result" fontSize="15" color="#ffffff" alignment="MiddleCenter" preferredHeight="44"></Text>
  </VerticalLayout>
</Panel>
]]

function onLoad()
    UI.setXml(PANEL)
    local ok, problem = pcall(build_table)
    if not ok then printToAll("Battle Sim could not lay out the table: " .. tostring(problem), {1, 0.4, 0.4}) end
    printToAll("Battle Sim script " .. VERSION .. " loaded.", {0.5, 0.8, 1})
    -- The panel exists a moment after setXml: say then that the script runs.
    Wait.time(function() if not connected then set_status(false, "script running, first request not sent yet") end end, 1)
    Wait.time(function()
        local ok, problem = pcall(poll)
        if not ok then set_status(false, "script error: " .. tostring(problem)) end
    end, 0.3, -1)
end
