-- media-menu.lua: the menu of the house's Media player (mpv --script, role media), made for the touchmouse:
-- Enter, Menu or a right click (two fingers on the touchmouse) opens it; up / down, the wheel or the pointer move;
-- Enter, right or a click picks; Back, Esc, left, a right click or a click beside it closes.
-- Voice / Quality: a film the house sent with its menu (ctl.py play {menu}: script-message media-load <json>) - another
-- voice or quality opens at the same second, pause kept. Subtitles: the file's own and the ones added; picked at once.
-- Without a menu: the file's own sound tracks and subtitles. The words: labels.json beside this file (the house's
-- language, written at install), English without it.
local mp = require "mp"
local utils = require "mp.utils"

local SCRIPT = debug.getinfo(1, "S").source:gsub("^@", "")
local L = {voice = "Voice", sound = "Sound", quality = "Quality", subs = "Subtitles", off = "off", subs_off = "Off",
           auto = "Auto", pause = "Pause", resume = "Resume", stop = "Stop", close = "Close", player = "Player",
           prev_ep = "Previous episode", next_ep = "Next episode", next_season = "Next season", starting = "Starting...",
           season = "Season", episode = "Episode"}
do
    local f = io.open((SCRIPT:match("^(.*)/[^/]*$") or ".") .. "/labels.json", "r")
    if f then
        local d = utils.parse_json(f:read("*a") or "")
        f:close()
        if type(d) == "table" then for k, v in pairs(d) do if type(v) == "string" and L[k] then L[k] = v end end end
    end
end
mp.set_property_native("user-data/media-menu", 1)

local film = nil        -- {title, voices = {{title, qualities, urls = {q = url}, subs = {{title, lang, url}}}}, voice, quality, sub}
local cur_url = nil     -- the address we opened: another file (opened by anyone else) drops the film
local our_title = nil   -- the title we set: only that one is taken off another file
local ask_n = 0          -- the episodes asked of the house (user-data/media-ask: ctl.py status shows it, the house plays it)
local overlay = mp.create_osd_overlay("ass-events")
local menu = nil        -- {level, title, items = {{text, act, cur}}, sel, x0, x1, y0, lh}
local timer = nil
-- only while the menu is open (every forced binding of a script shares one section: the open keys are not in here)
local MAX_ROWS = 12      -- a longer list (the episodes of a season) scrolls with the selection
local MENU_KEYS = {"UP", "DOWN", "WHEEL_UP", "WHEEL_DOWN", "RIGHT", "LEFT", "BACK", "ESC", "MBTN_LEFT", "MBTN_LEFT_DBL"}
local OPEN_KEYS = {"ENTER", "KP_ENTER", "MENU", "MBTN_RIGHT"}      -- always: open the menu, or act in it

local function qname(q) return q == "auto" and L.auto or (tonumber(q) and (q .. "p") or q) end
local function voice() return film and film.voices[film.voice] end
local function pos() return mp.get_property_number("time-pos") or 0 end

local function open_url(url, start, title)
    cur_url, our_title = url, title or ""
    mp.set_property("force-media-title", our_title)
    mp.set_property("start", (start and start > 0) and tostring(start) or "none")
    mp.commandv("loadfile", url, "replace")
end

local function pick_quality(v, want)
    for _, q in ipairs(v.qualities) do if q == want then return q end end
    local best, w = nil, tonumber(want)                  -- the nearest one not above it, else the lowest
    for _, q in ipairs(v.qualities) do
        local n = tonumber(q)
        if n and w and n <= w and (not best or n > tonumber(best)) then best = q end
    end
    if best then return best end
    local low = nil
    for _, q in ipairs(v.qualities) do if tonumber(q) and (not low or tonumber(q) < tonumber(low)) then low = q end end
    return low or v.qualities[1]
end

local function publish()          -- ctl.py status shows the film's voices and qualities (the house's player card)
    if not film then pcall(mp.del_property, "user-data/media-film"); return end
    local names = {}
    for i, v in ipairs(film.voices) do names[i] = v.title end
    mp.set_property_native("user-data/media-film", {voice = film.voice, quality = film.quality, voices = names,
        qualities = voice().qualities})
end

local function play_film(start)
    local v = voice()
    film.quality = pick_quality(v, film.quality)
    publish()
    open_url(v.urls[film.quality], start, (film.title ~= "" and (film.title .. " \226\128\148 ") or "") .. v.title)
end

local function tracks(kind)
    local out = {}
    for _, t in ipairs(mp.get_property_native("track-list") or {}) do if t.type == kind then out[#out + 1] = t end end
    return out
end

local function track_name(t)
    local s = t.title or t.lang or ("#" .. t.id)
    if t.lang and t.title and not t.title:find(t.lang, 1, true) then s = s .. " (" .. t.lang .. ")" end
    return s
end

mp.register_event("file-loaded", function()
    mp.set_property("start", "none")
    if not film then return end
    if mp.get_property("path") ~= cur_url then        -- another file: no film menu, and not our title on it
        film = nil                                    -- (a title ctl.py set for it stays)
        publish()
        if our_title ~= "" and mp.get_property("force-media-title") == our_title then mp.set_property("force-media-title", "") end
        our_title = nil
        return
    end
    for _, s in ipairs(voice().subs or {}) do mp.commandv("sub-add", s.url, "auto", s.title, s.lang or "") end
    local sid = "no"
    for _, t in ipairs(tracks("sub")) do if film.sub and t.title == film.sub then sid = t.id end end
    mp.set_property("sid", tostring(sid))
    mp.osd_message(voice().title .. " \194\183 " .. qname(film.quality), 4)
end)
mp.register_event("end-file", function(e) if e.reason == "error" then mp.set_property("start", "none") end end)

---------------------------------------------------------------- the menu
local close_menu, build_top
local function esc(s) return (tostring(s):gsub("\\", "\\\\"):gsub("{", "\\{"):gsub("}", "\\}"):gsub("\n", " ")) end

local function render()
    if not menu then overlay:remove(); return end
    local w, h = mp.get_osd_size()
    if not w or w == 0 or not h or h == 0 then w, h = 1920, 1080 end
    local rh = 1080
    local rw = math.floor(rh * w / h)
    overlay.res_x, overlay.res_y = rw, rh
    local all = #menu.items
    local fs, lh, n = 50, 70, math.min(all, MAX_ROWS)
    menu.top = math.max(1, math.min(menu.top or 1, menu.sel, all - n + 1))
    if menu.sel > menu.top + n - 1 then menu.top = menu.sel - n + 1 end
    local bw, bh = math.min(1100, rw - 80), (n + 1) * lh + 40
    local x0, y0 = math.floor((rw - bw) / 2), math.floor((rh - bh) / 2)
    menu.x0, menu.x1, menu.lh, menu.y0 = x0, x0 + bw, lh, y0 + 20 + lh
    local a = {string.format("{\\an7\\pos(%d,%d)\\bord0\\shad0\\1c&H101010&\\1a&H30&\\p1}m 0 0 l %d 0 %d %d 0 %d{\\p0}",
        x0, y0, bw, bw, bh, bh),
        string.format("{\\an4\\pos(%d,%d)\\fs%d\\bord0\\shad0\\1c&H9A9A9A&}%s", x0 + 40, y0 + 20 + lh / 2, fs - 6,
            esc(menu.title .. (all > n and string.format("  (%d/%d)", menu.sel, all) or "")))}
    for i = menu.top, menu.top + n - 1 do
        local it = menu.items[i]
        local y = menu.y0 + (i - menu.top) * lh + lh / 2
        if i == menu.sel then
            a[#a + 1] = string.format("{\\an7\\pos(%d,%d)\\bord0\\shad0\\1c&H505050&\\1a&H20&\\p1}m 0 0 l %d 0 %d %d 0 %d{\\p0}",
                x0 + 16, y - lh / 2 + 4, bw - 32, bw - 32, lh - 8, lh - 8)
        end
        a[#a + 1] = string.format("{\\an4\\pos(%d,%d)\\fs%d\\bord0\\shad0\\1c%s}%s%s", x0 + 40, y, fs,
            i == menu.sel and "&H00D7FF&" or "&HFFFFFF&", it.cur and "\226\151\143 " or "   ", esc(it.text))
    end
    overlay.data = table.concat(a, "\n")
    overlay:update()
end

local function arm_timer()
    if timer then timer:kill() end
    timer = mp.add_timeout(25, function() close_menu() end)
end

local function show(level, title, items, sel)
    menu = {level = level, title = title, items = items, sel = sel or 1}
    if not sel then for i, it in ipairs(items) do if it.cur then menu.sel = i end end end
    arm_timer(); render()
end

local function voice_menu()
    local items = {}
    if film then
        for i, v in ipairs(film.voices) do
            items[#items + 1] = {text = v.title, cur = (i == film.voice), act = function()
                if i ~= film.voice then film.voice = i; play_film(pos()) end
                close_menu() end}
        end
    else
        local cur = mp.get_property("aid")
        for _, t in ipairs(tracks("audio")) do
            items[#items + 1] = {text = track_name(t), cur = (tostring(t.id) == cur), act = function()
                mp.set_property("aid", tostring(t.id)); mp.osd_message(L.sound .. ": " .. track_name(t), 3); close_menu() end}
        end
    end
    show("voice", film and L.voice or L.sound, items)
end

local function quality_menu()
    local items = {}
    for _, q in ipairs(voice().qualities) do
        items[#items + 1] = {text = qname(q), cur = (q == film.quality), act = function()
            if q ~= film.quality then film.quality = q; play_film(pos()) end
            close_menu() end}
    end
    show("quality", L.quality, items)
end

local function sub_menu()
    local cur = mp.get_property("sid")
    local items = {{text = L.subs_off, cur = (cur == "no" or cur == nil), act = function()
        mp.set_property("sid", "no"); if film then film.sub = nil end
        mp.osd_message(L.subs .. ": " .. L.off, 3); close_menu() end}}
    for _, t in ipairs(tracks("sub")) do
        items[#items + 1] = {text = track_name(t), cur = (tostring(t.id) == cur), act = function()
            mp.set_property("sid", tostring(t.id)); if film then film.sub = t.title end
            mp.osd_message(L.subs .. ": " .. track_name(t), 3); close_menu() end}
    end
    show("sub", L.subs, items)
end

build_top = function()
    local items = {}
    local sid, subname = mp.get_property("sid"), L.off
    for _, t in ipairs(tracks("sub")) do if tostring(t.id) == sid then subname = track_name(t) end end
    if film then
        items[#items + 1] = {text = L.voice .. ": " .. voice().title, act = voice_menu}
        items[#items + 1] = {text = L.quality .. ": " .. qname(film.quality), act = quality_menu}
    elseif #tracks("audio") > 1 then
        local an, aid = "", mp.get_property("aid")
        for _, t in ipairs(tracks("audio")) do if tostring(t.id) == aid then an = track_name(t) end end
        items[#items + 1] = {text = L.sound .. ": " .. an, act = voice_menu}
    end
    if #tracks("sub") > 0 then items[#items + 1] = {text = L.subs .. ": " .. subname, act = sub_menu} end
    local sr = film and film.series            -- a series: the previous / next episode, the next season (the house plays it)
    if sr then
        local function ask(kind, s, e)
            ask_n = ask_n + 1
            mp.set_property_native("user-data/media-ask", {n = ask_n, ask = kind, season = s, episode = e})
            close_menu()
            mp.osd_message(L.starting, 8)
        end
        -- any episode: Season / Episode lists (the house sent them); the episode playing now is marked
        local function episode_menu(season, eps)
            local items = {}
            for _, e in ipairs(eps) do
                local here = (season == sr.season and e == sr.episode)
                items[#items + 1] = {text = L.episode .. " " .. e, cur = here, act = function()
                    if here then close_menu() else ask("pick", season, e) end end}
            end
            show("episode", L.season .. " " .. season, items)
        end
        local function season_menu()
            if #sr.seasons == 1 then return episode_menu(sr.seasons[1][1], sr.seasons[1][2]) end
            local items = {}
            for _, s in ipairs(sr.seasons) do
                items[#items + 1] = {text = L.season .. " " .. s[1], cur = (s[1] == sr.season), act = function() episode_menu(s[1], s[2]) end}
            end
            show("season", L.season, items)
        end
        if type(sr.seasons) == "table" and #sr.seasons > 0 then
            items[#items + 1] = {text = L.season .. " " .. sr.season .. " \194\183 " .. L.episode .. " " .. sr.episode, act = season_menu}
        end
        if sr.next then items[#items + 1] = {text = "\226\143\173 " .. L.next_ep, act = function() ask("next") end} end
        if sr.prev then items[#items + 1] = {text = "\226\143\174 " .. L.prev_ep, act = function() ask("prev") end} end
        if sr.season_next then items[#items + 1] = {text = "\226\143\173\226\143\173 " .. L.next_season, act = function() ask("season") end} end
    end
    items[#items + 1] = {text = mp.get_property_bool("pause") and ("\226\150\182 " .. L.resume) or ("\226\157\154\226\157\154 " .. L.pause), act = function()
        mp.commandv("cycle", "pause"); close_menu() end}
    items[#items + 1] = {text = "\226\150\160 " .. L.stop, act = function() close_menu(); mp.commandv("stop") end}   -- off the screen
    items[#items + 1] = {text = L.close, act = function() close_menu() end}
    show("top", film and film.title ~= "" and film.title or (mp.get_property("media-title") or L.player), items, 1)
end

local function move(d)
    if not menu then return end
    menu.sel = (menu.sel - 1 + d) % #menu.items + 1
    arm_timer(); render()
end

local function activate()
    local it = menu and menu.items[menu.sel]
    if it and it.act then it.act() end
end

local function back()
    if not menu then return end
    if menu.level == "top" then close_menu() else build_top() end
end

local function hit()
    if not menu or not menu.y0 then return nil end
    local m = mp.get_property_native("mouse-pos")
    local _, h = mp.get_osd_size()
    if not m or not h or h == 0 then return nil end
    local s = h / 1080
    local x, y = m.x / s, m.y / s
    if x < menu.x0 or x > menu.x1 then return nil end
    local i = math.floor((y - menu.y0) / menu.lh) + (menu.top or 1)
    return (i >= (menu.top or 1) and i <= math.min(#menu.items, (menu.top or 1) + MAX_ROWS - 1)) and i or nil
end

local function on_mouse_move()
    local i = hit()
    if i and i ~= menu.sel then menu.sel = i; arm_timer(); render() end
end

local function click()
    local i = hit()
    if i then menu.sel = i; activate() else close_menu() end
end

local menu_fns = {UP = function() move(-1) end, DOWN = function() move(1) end,
    WHEEL_UP = function() move(-1) end, WHEEL_DOWN = function() move(1) end,
    ENTER = activate, KP_ENTER = activate, RIGHT = activate, MENU = back,
    LEFT = back, BACK = back, ESC = back, MBTN_LEFT = click, MBTN_RIGHT = back, MBTN_LEFT_DBL = function() end}

local function open_menu()
    if menu or mp.get_property_bool("idle-active") then return end
    for _, k in ipairs(MENU_KEYS) do
        mp.add_forced_key_binding(k, "media-menu-" .. k, menu_fns[k], {repeatable = (k == "UP" or k == "DOWN")})
    end
    mp.observe_property("mouse-pos", "native", on_mouse_move)
    build_top()
end

close_menu = function()
    if not menu then return end
    menu = nil
    if timer then timer:kill(); timer = nil end
    mp.unobserve_property(on_mouse_move)
    for _, k in ipairs(MENU_KEYS) do mp.remove_key_binding("media-menu-" .. k) end
    render()
end

-- the arrows seek like the house's card (10 s, up / down a minute); the menu's own bindings win while it is open
mp.add_key_binding("LEFT", "media-seek-back", function() mp.commandv("osd-msg-bar", "seek", "-10") end, {repeatable = true})
mp.add_key_binding("RIGHT", "media-seek-on", function() mp.commandv("osd-msg-bar", "seek", "10") end, {repeatable = true})
mp.add_key_binding("UP", "media-seek-min-on", function() mp.commandv("osd-msg-bar", "seek", "60") end)
mp.add_key_binding("DOWN", "media-seek-min-back", function() mp.commandv("osd-msg-bar", "seek", "-60") end)
mp.register_event("file-loaded", function() mp.set_property_bool("fullscreen", true) end)

-- the controls (mpv's OSC) only while the pointer moves: shown on a move, gone OSC_HIDE_S after the last one, wherever the
-- pointer rests (the OSC's own "auto" keeps them while the pointer is over them - the touchmouse leaves it at the bottom)
local OSC_HIDE_S = 3       -- time to reach a button of it and tap
local osc_timer, last_xy, osc_on
-- the OSC's osc-visibility hides it and turns its buttons off on EVERY call, the same mode too (mpv 0.37 visibility_mode:
-- always_on(false) + disable_key_bindings("input")): sent on each move it flickered and took no click. So only a change
-- is sent; a move while it shows only puts its hiding off.
local function osc(mode)
    if osc_on == (mode == "auto") then return end
    osc_on = (mode == "auto")
    mp.commandv("script-message", "osc-visibility", mode, "no-osd")
end
mp.observe_property("mouse-pos", "native", function(_, p)
    if type(p) ~= "table" or p.x == nil then return end
    local xy = p.x .. ":" .. p.y
    if xy == last_xy then return end
    local first = last_xy == nil
    last_xy = xy
    if first then return end                -- the pointer's place when mpv starts: not a move
    osc("auto")
    if osc_timer then osc_timer:kill() end
    osc_timer = mp.add_timeout(OSC_HIDE_S, function() osc("never") end)
end)
mp.register_event("file-loaded", function() osc_on = nil; osc("never") end)

-- the mouse of a TV player (the touchmouse): a click on the picture pauses / goes on, a double click never leaves full
-- screen (it showed the window's title), the wheel (two fingers) seeks 10 s; the OSC's buttons win while it is shown
-- under the pointer, the menu's keys while it is open
mp.add_key_binding("MBTN_LEFT", "media-click-pause", function() mp.commandv("osd-msg", "cycle", "pause") end)
mp.add_key_binding("MBTN_LEFT_DBL", "media-no-dbl", function() end)
mp.add_key_binding("WHEEL_UP", "media-wheel-on", function() mp.commandv("osd-msg-bar", "seek", "10") end)
mp.add_key_binding("WHEEL_DOWN", "media-wheel-back", function() mp.commandv("osd-msg-bar", "seek", "-10") end)

for _, k in ipairs(OPEN_KEYS) do            -- instead of Enter = next file and a right click = pause
    mp.add_forced_key_binding(k, "media-open-" .. k, function() if menu then menu_fns[k]() else open_menu() end end)
end
mp.observe_property("osd-dimensions", "native", function() if menu then render() end end)
mp.observe_property("idle-active", "bool", function(_, idle) if idle then close_menu() end end)

---------------------------------------------------------------- messages
mp.register_script_message("media-load", function(js)
    local d, err = utils.parse_json(js)
    if type(d) ~= "table" or type(d.voices) ~= "table" or #d.voices == 0 then
        mp.msg.error("media-load: " .. tostring(err or "no voices")); return
    end
    film = {title = d.title or "", voices = d.voices, voice = tonumber(d.voice) or 1, quality = tostring(d.quality or ""),
            sub = type(d.sub) == "string" and d.sub ~= "" and d.sub or nil,       -- the subtitles picked: on at the start
            series = type(d.series) == "table" and d.series or nil}              -- a series: its episode items
    if not film.voices[film.voice] then film.voice = 1 end
    play_film(tonumber(d.start) or 0)
end)
mp.register_script_message("media-menu", function() if menu then close_menu() else open_menu() end end)
mp.register_script_message("media-pick", function(v, q)      -- the house's card: another voice / quality, same second
    if not film then return end
    v = tonumber(v)
    if v and v >= 1 and film.voices[v] then film.voice = v end
    if q and q ~= "" then film.quality = q end
    play_film(pos())
end)
