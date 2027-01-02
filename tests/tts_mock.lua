--[[ Runs tts/battle_sim_table.lua outside Tabletop Simulator, with stand-ins for the parts
of its scripting API the script uses and a scripted player, against a running tts_bridge.py.

    lua tts_mock.lua <battle_sim_table.lua> <port>

Prints "mock ok" and exits 0 when the game was played to its end. ]]

local script_path, port = arg[1], arg[2]

-- ---------------------------------------------------------------- JSON
local function decode(text)
    local at = 1
    local value
    local function space() at = text:find("%S", at) or #text + 1 end
    local function fail(what) error("bad JSON at " .. at .. ": " .. what) end
    local function string_()
        local out = {}
        at = at + 1
        while true do
            local c = text:sub(at, at)
            if c == "" then fail("string") end
            if c == '"' then at = at + 1 return table.concat(out) end
            if c == "\\" then
                local e = text:sub(at + 1, at + 1)
                if e == "u" then
                    table.insert(out, utf8.char(tonumber(text:sub(at + 2, at + 5), 16)))
                    at = at + 6
                else
                    table.insert(out, ({n = "\n", t = "\t", r = "\r", b = "\b", f = "\f"})[e] or e)
                    at = at + 2
                end
            else
                table.insert(out, c)
                at = at + 1
            end
        end
    end
    function value()
        space()
        local c = text:sub(at, at)
        if c == "{" then
            local out = {}
            at = at + 1
            space()
            if text:sub(at, at) == "}" then at = at + 1 return out end
            while true do
                space()
                local key = string_()
                space()
                at = at + 1                    -- :
                out[key] = value()
                space()
                local sep = text:sub(at, at)
                at = at + 1
                if sep == "}" then return out end
                if sep ~= "," then fail("object") end
            end
        elseif c == "[" then
            local out = {}
            at = at + 1
            space()
            if text:sub(at, at) == "]" then at = at + 1 return out end
            while true do
                table.insert(out, value())
                space()
                local sep = text:sub(at, at)
                at = at + 1
                if sep == "]" then return out end
                if sep ~= "," then fail("array") end
            end
        elseif c == '"' then return string_()
        elseif text:sub(at, at + 3) == "true" then at = at + 4 return true
        elseif text:sub(at, at + 4) == "false" then at = at + 5 return false
        elseif text:sub(at, at + 3) == "null" then at = at + 4 return nil
        else
            local number = text:match("^-?%d+%.?%d*[eE]?[-+]?%d*", at)
            if not number or number == "" then fail("value") end
            at = at + #number
            return tonumber(number)
        end
    end
    return value()
end
JSON = {decode = decode}

-- ---------------------------------------------------------------- the API stand-ins
local now, waits, printed, ui = 0, {}, {}, {}
local objects, guid = {}, 0

WebRequest = {get = function(url, callback)
    local pipe = io.popen("curl -s --noproxy '*' --max-time 20 '" .. url .. "'")
    local text = pipe:read("a")
    local ok = pipe:close()
    callback({is_error = not ok or text == "", error = "no answer", text = text, response_code = 200})
end}
Wait = {
    time = function(fn, seconds, repetitions) table.insert(waits, {at = now + seconds, fn = fn, every = seconds, left = repetitions or 1}) end,
    condition = function(fn, condition, timeout, on_timeout)
        table.insert(waits, {condition = condition, fn = fn, until_ = now + (timeout or 1e9), on_timeout = on_timeout})
    end,
}
UI = {
    setXml = function(xml) ui.xml = xml end,
    setValue = function(id, text)
        ui[id] = text
        if id == "bs_card_dice" and text:find("^With .+%(.+%)\n") then ui.named_hit = text end
        if id == "bs_card_dice" and text:find("^Against .+%(.+%)\n") then ui.named_block = text end
        -- The fullest action card of the game, to show at the end.
        if id == "bs_card_result" and text ~= "" and (ui.bs_card_dice or ""):find("\n", 1, true) and ui.bs_card_action:find(" at ", 1, true) then
            ui.card = ui.bs_card_title .. " | " .. ui.bs_card_action .. " | " .. ui.bs_card_dice:gsub("\n", " / ") .. " | " .. text
        end
    end,
    setAttribute = function(id, name, text) ui[id .. "." .. name] = text end,
}
Global = {setVectorLines = function(lines) ui.lines = #lines end}
function printToAll(text) table.insert(printed, text) end

local function object(name, tags, memo, x, z)
    guid = guid + 1
    local o = {guid = "g" .. guid, name = name, tags = tags or {}, memo = memo, pos = {x = x, y = 1, z = z}, moves = 0, resting = true}
    function o.getTags() return o.tags end
    function o.getName() return o.name end
    function o.setName(text) o.name = text end
    function o.getGUID() return o.guid end
    function o.getPosition() return o.pos end
    function o.setPositionSmooth(p) o.pos = {x = p.x, y = p.y, z = p.z} o.moves = o.moves + 1 end
    function o.setRotationSmooth() end
    function o.getBoundsNormalized() return {size = {x = 1, y = 1, z = 1}} end
    function o.highlightOn() end
    function o.isDestroyed() return o.destroyed == true end
    function o.destruct() o.destroyed = true end
    function o.randomize() end          -- as seen in the game: a die stays as it was dropped
    function o.roll() end
    function o.getValue() return o.value end
    function o.hasTag(tag) for _, t in ipairs(o.tags) do if t == tag then return true end end return false end
    function o.addTag(tag) table.insert(o.tags, tag) end
    function o.setLock() end
    function o.getScale() return o.scale or {x = 1, y = 1, z = 1} end
    function o.setScale(s) o.scale = s end
    function o.setPosition(p) o.pos = {x = p.x, y = p.y, z = p.z} end
    function o.setColorTint() end
    o.buttons = {}
    function o.getButtons()
        local list = {}
        for k, b in ipairs(o.buttons) do list[k] = {index = k - 1, click_function = b.click_function, label = b.label} end
        return list
    end
    function o.createButton(b) table.insert(o.buttons, b) labels_made = (labels_made or 0) + 1 end
    function o.editButton(b) o.buttons[b.index + 1].label = b.label labels_changed = (labels_changed or 0) + 1 end
    function o.removeButton(index) table.remove(o.buttons, index + 1) end
    o.TextTool = {setValue = function(text) o.name = text end, setFontSize = function() end, setFontColor = function() end}
    return o
end
function getObjects() return objects end
spawned = {}                    -- what the script put on the table, by kind
faces_seen = {}                 -- how often each face of a die came up
function spawnObject(spec)
    local made = object(spec.type, {}, "", spec.position.x, spec.position.z)
    made.pos.y = spec.position.y
    if spec.type == "BlockSquare" then made.getBoundsNormalized = function() return {size = {x = 2, y = 2, z = 2}} end end
    if spec.type == "Die_6" then
        -- The face that is up follows from how the die was turned when it was dropped.
        local r = spec.rotation
        local side = {[0] = {[0] = 2, [90] = 3, [180] = 5, [270] = 4}, [180] = {[0] = 5, [90] = 4, [180] = 2, [270] = 3}}
        made.value = r.x == 90 and 1 or r.x == 270 and 6 or side[r.x][r.z]
        faces_seen[made.value] = (faces_seen[made.value] or 0) + 1
    end
    spawned[spec.type] = spawned[spec.type] or {}
    table.insert(spawned[spec.type], made)
    if spec.type ~= "Die_6" then table.insert(objects, made) end
    spec.callback_function(made)
    return made
end
function broadcastToAll(text) table.insert(printed, "BROADCAST " .. text) end

-- ---------------------------------------------------------------- the armies, as the importer leaves them
local function fetch(path)
    local pipe = io.popen("curl -s --noproxy '*' --max-time 20 'http://127.0.0.1:" .. port .. path .. "'")
    local text = pipe:read("a")
    pipe:close()
    return decode(text)
end
local setup = fetch("/poll?after=0&wait=5").messages[1]
assert(setup.t == "setup", "no setup")
local tags = 0
-- "far" (a third argument) leaves the armies the way a real table had them: the player's
-- army on the high-z side, a Hero and its unit as one imported unit named after the Hero,
-- a unit with a name of its own, one model too many, another army's unit lying around,
-- and the models standing below zero.
local far = arg[3] == "far"
local function import(name, count, side, shown)
    tags = tags + 1
    for k = 1, count do
        local memo = '{"unitName":"' .. (shown or (name .. " w/ Something, Other")) .. '","unitId":"u' .. tags .. '"}'
        local o = object("[b]" .. name .. "[/b]\r\n[ef4444][b]Q5[/b]+[-]", {"OPRAFTTS_army_id_a" .. side, "OPRAFTTS_unit_id_u" .. tags},
            memo, 50 + k, ((side == 0) ~= far) and -40 - tags or 40 + tags)
        if far then o.pos.y = -0.35 end
        table.insert(objects, o)
    end
end
for k, u in ipairs(setup.units) do
    if u.from then                                       -- comes with Spawn or Split: in no list
    elseif not far then
        import(u.name, u.models - (u.hero and 1 or 0), u.side)
        if u.hero then import(u.hero, 1, u.side) end
    elseif u.hero then
        import(u.hero, u.models, u.side, u.hero)
    else
        import(u.name, u.models + (k == 1 and 1 or 0), u.side, k == 2 and ("Jimmy (" .. u.name .. ")") or nil)
    end
end
if far then import("Somebody Else", 1, 2) end
table.insert(objects, object("a rock", {}, "", 0, 0))

-- ---------------------------------------------------------------- the script and a player
math.randomseed(7)
dofile(script_path)
onLoad()

local tries, last, asked, over = 0, nil, 0, false
local function ping_unit(id)
    local entry = bs_units()[id]
    assert(entry and #entry.models > 0, "no models for unit " .. tostring(id) .. "\n" .. table.concat(printed, "\n"))
    onPlayerPing(nil, entry.models[1].getPosition(), entry.models[1])
end
local function bs_round() return tonumber((ui.bs_banner or ""):match("Round (%d)") or 1) end
local kinds = {}
local function player()
    local q = bs_question()
    if not q then return end
    if q ~= last then
        local refused = false
        for k = (ui.mark or 0) + 1, #printed do refused = refused or printed[k]:find("Not allowed", 1, true) ~= nil end
        if not refused then tries = 0 end
        if asked == 0 then
            -- Before anything is deployed every model still waits where its army was put.
            for _, entry in pairs(bs_units()) do
                for _, o in ipairs(entry.models) do assert(entry.side ~= 0 or o.moves == 0, "models were moved before they were deployed") end
            end
        end
        last, asked = q, asked + 1
        kinds[q.what] = true
    end
    tries = tries + 1
    ui.mark = #printed
    if q.what == "activate_unit" and #q.delay > 0 then
        assert(ui["bs_none.active"] == "true" and ui["bs_none.text"] == "Wait")
        kinds.delay = true
        bs_none_clicked()
    elseif q.what == "deploy_unit" or q.what == "activate_unit" then
        ping_unit(q.units[1])
    elseif q.what == "ambush" or q.what == "scout" or q.what == "strike_back" or q.what == "leave" or q.what == "withdraw" then
        assert(ui["bs_yes.active"] == "true" and ui["bs_no.active"] == "true")
        if q.what == "strike_back" then bs_no_clicked() else bs_yes_clicked() end
    elseif q.what == "load" or q.what == "redeploy" or q.what == "activate_again" or q.what == "coordinate" then
        assert(ui["bs_none.active"] == "true")
        if q.what == "load" and #q.units < 5 then bs_none_clicked() else ping_unit(q.units[1]) end
    elseif q.what == "arrive" or q.what == "return" then
        if tries == 60 then bs_none_clicked()            -- refused if it has to come back
        else onPlayerPing(nil, world(3 + (8 * tries + tries // 54) % 66, 4 + 8 * (tries // 9 % 6)), nil) end
    elseif q.what == "spawn" or q.what == "split" then
        assert(ui["bs_none.active"] == "true" and ui["bs_prompt"]:find("brings a new unit of", 1, true), tostring(ui["bs_prompt"]))
        if tries > 24 then bs_none_clicked()
        else onPlayerPing(nil, world(q.at[1] + 9 * math.cos(tries * 0.8), q.at[2] + 9 * math.sin(tries * 0.8)), nil) end
    elseif q.what == "vanguard" then
        bs_none_clicked()
    elseif q.what == "deploy_spot" then
        local x, y = 6 + 9 * ((tries - 1) % 8), 4 + 3 * ((tries - 1) // 8)
        onPlayerPing(nil, world(x, y), nil)
    elseif q.what == "order" then
        assert((ui["bs_rush.active"] == "false") == (q.aircraft == true), "a Rush is offered to an Aircraft, or not to another unit")
        if q.aircraft then print("aircraft: " .. tostring(ui["bs_prompt"])) end
        if q.carried and tries == 1 and bs_round() > 1 then
            bs_action(nil, nil, "bs_advance")
            onPlayerPing(nil, world(36, 24), nil)
            bs_apply_clicked()
        elseif q.carried then bs_action(nil, nil, "bs_stay") bs_apply_clicked()
        elseif tries == 1 and q.cast then bs_action(nil, nil, "bs_cast")
        elseif tries == 1 and #q.board > 0 then
            bs_action(nil, nil, "bs_board")
            ping_unit(q.board[1])
            bs_apply_clicked()
        elseif tries == 1 and q.free > 0 then
            bs_action(nil, nil, "bs_hold")
            onPlayerPing(nil, world(36, 24), nil)
            bs_apply_clicked()
        elseif tries == 1 then
            bs_action(nil, nil, "bs_advance")
            local o = setup.objectives[1 + q.unit % #setup.objectives]
            onPlayerPing(nil, world(o[1], o[2]), nil)
            bs_apply_clicked()
        else
            bs_action(nil, nil, "bs_hold")
            bs_apply_clicked()
        end
    elseif q.what == "targets" then
        ping_unit(q.units[1])
        bs_apply_clicked()
    end
end

for step = 1, 200000 do
    now = now + 0.1
    local due = waits
    waits = {}
    for _, w in ipairs(due) do
        if w.condition then
            if w.condition() then w.fn()
            elseif now >= w.until_ then (w.on_timeout or w.fn)()
            else table.insert(waits, w) end
        elseif now >= w.at then
            w.fn()
            if w.left < 0 or w.left > 1 then
                w.left = w.left < 0 and w.left or w.left - 1
                w.at = now + w.every
                table.insert(waits, w)
            end
        else table.insert(waits, w) end
    end
    if (ui.bs_prompt or ""):find("Game over", 1, true) then over = true break end
    player()
end

local text = table.concat(printed, "\n")
assert(not text:find("script error", 1, true), text)
assert(over, "the game did not end:\n" .. table.concat(printed, "\n", math.max(1, #printed - 15)))
assert(text:find("units matched", 1, true), "armies were not matched")
assert(text:find("to hit", 1, true), "no dice were rolled")
assert(not text:find("Rolling", 1, true), "a roll without a reason")
assert(ui["bs_status"] == "Connected" and (ui.bs_banner or ""):find("Round 4 of 4", 1, true), tostring(ui.bs_banner))
local moved, away = 0, 0
for _, o in ipairs(objects) do
    if o.moves > 0 then moved = moved + 1 end
    if o.pos.x > 40 and o.moves > 0 then away = away + 1 end
end
assert(moved > 10 and away > 0, "models moved: " .. moved .. ", removed: " .. away)
local names = {}
for k in pairs(kinds) do table.insert(names, k) end
table.sort(names)
print("asked: " .. table.concat(names, " "))
for _, line in ipairs(printed) do
    if line:find("Armies read", 1, true) or line:find("No models found", 1, true) or line:find("Other number", 1, true) then print(line) end
end
if far then assert(TURN == -1 and SURFACE == -0.35, "the table was not turned to the player's side") end
if LAYOUT then
    -- The Battle Sim table save: the script laid the table out itself, to size.
    local slabs, texts = spawned.BlockSquare or {}, spawned["3DText"] or {}
    assert(#slabs == 2 + #LAYOUT.terrain, "pieces laid out: " .. #slabs)
    assert(#texts == #LAYOUT.terrain + #LAYOUT.objectives + 4, "words laid out: " .. #texts)
    local mat = slabs[2]
    assert(mat.name == "Battlefield" and mat.scale.x == 36 and mat.scale.z == 24 and mat.hasTag("battle_sim_table"), "the mat is not 72 x 48")
    assert(SURFACE == 0.1 and TURN == 1, "the table's own height was not kept")
    local before = #slabs
    build_table()
    assert(#spawned.BlockSquare == before, "laid out twice")
    print("table laid out: " .. #slabs .. " pieces, " .. #texts .. " words")
end
assert(text:find("BROADCAST Round 2 of 4", 1, true), "the rounds were not announced")
if arg[3] == "uneven" then assert(text:find("BROADCAST All your units have activated", 1, true), "a run of the AI's activations was not explained") end
-- Fair dice: no face comes up much more often than another.
local total, most, least = 0, 0, math.huge
for face = 1, 6 do
    local n = faces_seen[face] or 0
    total, most, least = total + n, math.max(most, n), math.min(least, n)
end
assert(total > 150 and most < 1.6 * least, "the dice are not fair: " .. most .. " against " .. least .. " of " .. total)
assert((labels_made or 0) > 0 and (labels_changed or 0) > 0, "no health was shown on Tough units")
for id, entry in pairs(bs_units()) do
    for k, o in ipairs(entry.models) do
        assert(#o.buttons <= 1 and (k == 1 or #o.buttons == 0), "health labels pile up")
        if o.buttons[1] then assert(o.buttons[1].label:match("^%d+/%d+$"), o.buttons[1].label) end
        if o.buttons[1] then
            local full = tonumber(o.buttons[1].label:match("/(%d+)$"))
            assert(full > setup.units[id + 1].models, "health on a unit without Tough")
        end
    end
    for _, o in ipairs(entry.lost) do assert(#o.buttons == 0, "a removed model still shows health") end
end
assert(ui.card, "the action card was never filled")
assert(ui.named_hit and ui.named_block, "the card does not name the weapon of a roll")
assert(text:find("%]With [^\n]+%): [^\n]+ to hit, needing"), "the log does not name the weapon of a roll")
assert(text:find("%]Who goes first: roll 1 die, 1%-3: [^\n]+, 4%-6: "), "the log does not say what the first die is for")
-- Every roll says who rolls and what for.
for line in text:gmatch("[^\n]+") do
    if line:find("^%[cccccc%]") and (line:find(" roll %d+ dice") or line:find(" roll 1 die")) then
        assert(line:find(" to hit, needing %d%+") or line:find(" to block, needing %d%+") or line:find(": roll %d+ di[ce]+, "), "a roll without a reason: " .. line)
        assert(line:find("[Yy]our ") or line:find("[Tt]he AI's ") or line:find("Who goes first", 1, true), "a roll without a unit: " .. line)
    end
end
-- Units that Spawn and Split brought have a pawn for every model, and no more than that.
local pawns, wanted = 0, 0
for _, o in ipairs(spawned.Chess_Pawn or {}) do
    assert(not o.destroyed and o.name ~= "Chess_Pawn" and math.abs(o.scale.x - 1.2) + math.abs(o.scale.x - 1.7) < 0.51, "a pawn without a name or size")
    pawns = pawns + 1
end
for id, entry in pairs(bs_units()) do
    local u = setup.units[id + 1]
    if u.from and #entry.models + #entry.lost > 0 then
        assert(#entry.models + #entry.lost == u.models, u.name .. ": " .. #entry.models .. " and " .. #entry.lost .. " of " .. u.models)
        wanted = wanted + u.models
    end
end
assert(pawns == wanted, "pawns: " .. pawns .. ", needed: " .. wanted)
if pawns > 0 then print("new units: " .. pawns .. " pawns") end
print("card: " .. ui.card)
for line in text:gmatch("%][^\n]+: roll [^\n]+") do print("rule: " .. line:sub(2)) end
print("mock ok: " .. asked .. " questions, " .. moved .. " models moved, " .. away .. " removed")
