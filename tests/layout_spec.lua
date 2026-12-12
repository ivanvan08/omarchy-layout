-- Hermetic check of the placement rules in hypr/omarchy-layout.lua.
--
-- Fakes the compositor side (work area, target list, ctx:split, target:place) and runs the real
-- layout provider against a fixture profile, so the placement rules are verified without a session.
-- The fixture uses synthetic app names and an arbitrary work area: nothing here depends on the
-- machine the test runs on, and no personal setup is baked in.
--
-- Run with a private state dir, the test writes the fixture into it:
--   OMARCHY_LAYOUT_STATE=$(mktemp -d) lua5.4 tests/layout_spec.lua

local state_dir = os.getenv("OMARCHY_LAYOUT_STATE")
if not state_dir then
  io.stderr:write("set OMARCHY_LAYOUT_STATE to a scratch directory; refusing to use the live state\n")
  os.exit(2)
end

local module_path = os.getenv("OMARCHY_LAYOUT_MODULE")
if not module_path then
  local self = debug.getinfo(1, "S").source:sub(2)
  module_path = self:gsub("tests/layout_spec%.lua$", "hypr/omarchy-layout.lua")
end

local GAP = 12
local BAR = 30
local SCREEN = { w = 1200, h = 720 }
local AREA = { x = GAP, y = BAR + GAP, w = SCREEN.w - 2 * GAP, h = SCREEN.h - BAR - 2 * GAP }

-- Fixture: the documented schema, one leaf workspace, one nested workspace, a scratchpad entry.
local fixture = [[
return {
  ["version"] = 1,
  ["mode"] = "external",
  ["scratchpad"] = { { ["app"] = "scratch", ["class"] = "org.example.Terminal" } },
  ["workspaces"] = {
    ["1"] = { ["app"] = "browser", ["class"] = "org.example.Browser" },
    ["2"] = {
      ["split"] = "columns",
      ["ratios"] = { 0.5, 0.5 },
      ["children"] = {
        { ["split"] = "columns", ["ratios"] = { 0.5, 0.5 }, ["children"] = {
          { ["app"] = "chat-a", ["class"] = "org.example.ChatA" },
          { ["app"] = "chat-b", ["class"] = "org.example.ChatB", ["rule"] = false },
        } },
        { ["app"] = "editor", ["class"] = "org.example.Editor" },
      },
    },
  },
}
]]

-- Internal panel: the same profile, but the workspaces must fall back to the built-in scrolling
-- layout and get no cells at all.
local internal_fixture = [[
return {
  ["version"] = 1,
  ["mode"] = "internal",
  ["workspaces"] = {
    ["1"] = { ["app"] = "browser", ["class"] = "org.example.Browser" },
    ["2"] = { ["split"] = "rows", ["children"] = {
      { ["app"] = "chat-a", ["class"] = "org.example.ChatA" },
      { ["app"] = "editor", ["class"] = "org.example.Editor" },
    } },
  },
}
]]

local function write_profile(text)
  local handle = assert(io.open(state_dir .. "/profile.lua", "w"))
  handle:write(text)
  handle:close()
end

local registered, rules, window_rules, configs = nil, {}, {}, {}

hl = {
  layout = { register = function(_name, provider) registered = provider end },
  workspace_rule = function(spec) rules[#rules + 1] = spec end,
  window_rule = function(spec)
    window_rules[#window_rules + 1] = spec
    local rule = { spec = spec, enabled = spec.enabled ~= false }
    function rule:set_enabled(value)
      self.enabled = value
    end
    return rule
  end,
  config = function(cfg) configs[#configs + 1] = cfg end,
}

local function load_module()
  registered, rules, window_rules, configs = nil, {}, {}, {}
  dofile(module_path)
  assert(registered and registered.recalculate, "layout was not registered")
end

-- The compositor subtracts the gap from the ratio share of a split.
local function split(box, side, ratio)
  local x, y, w, h = box.x, box.y, box.w, box.h
  if side == "left" or side == "right" then
    local part = math.floor(ratio * (w + GAP) + 0.5) - GAP
    if side == "left" then
      return { x = x, y = y, w = part, h = h }
    end
    return { x = x + part + GAP, y = y, w = w - part - GAP, h = h }
  end
  local part = math.floor(ratio * (h + GAP) + 0.5) - GAP
  if side == "top" then
    return { x = x, y = y, w = w, h = part }
  end
  return { x = x, y = y + part + GAP, w = w, h = h - part - GAP }
end

-- The real targets are read-only host objects: writing a field to one raises
-- "attempt to modify read-only hl object". The fakes enforce the same rule, so any assignment the
-- layout makes to a host object fails the test instead of only spamming the compositor log.
local function make_target(klass, workspace, placed, states, index)
  local window = { class = klass, workspace = { id = workspace } }
  local state = { box = nil }
  states[klass] = state
  setmetatable(window, {
    __newindex = function()
      error("attempt to modify read-only hl object", 2)
    end,
  })

  local target = {}
  setmetatable(target, {
    __index = function(_, key)
      if key == "index" then
        return index
      end
      if key == "place" then
        return function(_, box)
          state.box = box
          placed[klass] = box
        end
      end
      if key == "set_box" then
        return function(_, box)
          state.box = box
          placed[klass] = box
        end
      end
      if key == "box" then
        return state.box
      end
      if key == "window" then
        return window
      end
      return nil
    end,
    __newindex = function()
      error("attempt to modify read-only hl object", 2)
    end,
  })
  return target
end

local function targets_for(classes, workspace, placed, states)
  local targets = {}
  for i, klass in ipairs(classes) do
    targets[#targets + 1] = make_target(klass, workspace, placed, states, i)
  end
  return targets
end

local function recalculate(targets)
  local ctx = { area = AREA, targets = targets }
  ctx.split = function(_, box, side, ratio)
    return split(box, side, ratio)
  end
  registered.recalculate(ctx)
end

local function run(classes, workspace)
  local placed, states = {}, {}
  recalculate(targets_for(classes, workspace, placed, states))
  return placed, states
end

local function fmt(box)
  return box and string.format("%d,%d %dx%d", box.x, box.y, box.w, box.h) or nil
end

local fails = 0
local function check(label, condition, detail)
  if not condition then
    fails = fails + 1
  end
  print(string.format("%-41s %s%s", label, condition and "PASS" or "FAIL", detail and ("  " .. detail) or ""))
end

local function overlaps(a, b)
  return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h
end

local function inside(box, area)
  return box.x >= area.x
    and box.y >= area.y
    and box.x + box.w <= area.x + area.w
    and box.y + box.h <= area.y + area.h
end

local function pairwise_disjoint(cells)
  for i = 1, #cells do
    for j = i + 1, #cells do
      if overlaps(cells[i], cells[j]) then
        return false, string.format("%s overlaps %s", fmt(cells[i]), fmt(cells[j]))
      end
    end
  end
  return true
end

--------------------------------------------------------------------------- external mode

write_profile(fixture)
load_module()

local classes = { "org.example.ChatA", "org.example.ChatB", "org.example.Editor" }
local nested = run(classes, 2)
local chat_a, chat_b, editor = nested[classes[1]], nested[classes[2]], nested[classes[3]]

check("every profile window is placed", chat_a and chat_b and editor)
check("cells are pairwise disjoint", pairwise_disjoint({ chat_a, chat_b, editor }))
check("cells stay inside the work area", inside(chat_a, AREA) and inside(chat_b, AREA) and inside(editor, AREA))
check("profile order is left to right", chat_a.x < chat_b.x and chat_b.x < editor.x,
  string.format("%s | %s | %s", fmt(chat_a), fmt(chat_b), fmt(editor)))
check("gap between adjacent cells is exact",
  chat_b.x - (chat_a.x + chat_a.w) == GAP and editor.x - (chat_b.x + chat_b.w) == GAP)
check("the two outer halves are equal", math.abs(editor.w - (chat_b.x + chat_b.w - chat_a.x)) <= 2,
  string.format("left block %d, right block %d", chat_b.x + chat_b.w - chat_a.x, editor.w))
check("the inner pair is equal within a pixel", math.abs(chat_a.w - chat_b.w) <= 1,
  string.format("%d vs %d", chat_a.w, chat_b.w))
check("every cell fills the workspace height", chat_a.h == AREA.h and editor.h == AREA.h)

local single = run({ "org.example.Browser" }, 1)
check("a single window fills the area",
  single["org.example.Browser"].w == AREA.w and single["org.example.Browser"].h == AREA.h,
  fmt(single["org.example.Browser"]))

local partial = run({ classes[1], classes[3] }, 2)
check("a missing app keeps its cell free",
  partial[classes[1]].x == chat_a.x and partial[classes[1]].w == chat_a.w, fmt(partial[classes[1]]))
check("a missing app does not shift the others",
  partial[classes[3]].x == editor.x and partial[classes[3]].w == editor.w, fmt(partial[classes[3]]))

local ok_extra, extra = pcall(run, { classes[1], classes[2], classes[3], "org.example.Other" }, 2)
check("the layout writes nothing to host objects", ok_extra, tostring(extra))
local other = extra and extra["org.example.Other"]
print("window outside the profile: " .. (fmt(other) or "NOT PLACED"))
check("a window outside the profile is placed", other ~= nil)
check("nothing overlaps the outside window", pairwise_disjoint({
  extra[classes[1]], extra[classes[2]], extra[classes[3]], other,
}))
check("the outside window takes the right side", other.x > extra[classes[3]].x,
  fmt(other) .. " vs " .. fmt(extra[classes[3]]))
check("the profile block keeps its left edge", extra[classes[1]].x == AREA.x)

check("an empty workspace is a no-op", next((run({}, 2))) == nil)

local layouts = {}
for _, rule in ipairs(rules) do
  layouts[tostring(rule.workspace)] = rule.layout
end
check("a rule is registered per profile workspace", #rules == 2, tostring(#rules))
check("ws 1 uses the custom layout", layouts["1"] == "lua:omarchy-layout", tostring(layouts["1"]))
check("ws 2 uses the custom layout", layouts["2"] == "lua:omarchy-layout", tostring(layouts["2"]))

-- Window rules: every profile window is sent to its workspace at map time, silently, with the class
-- matched exactly; the scratchpad entry (shared terminal class) and an opted-out leaf get none.
local rule_for = {}
for _, spec in ipairs(window_rules) do
  rule_for[spec.match.class] = spec.workspace
end
check("a window rule per profile window", #window_rules == 3, tostring(#window_rules))
check("the class is matched exactly and escaped", rule_for["^org\\.example\\.Editor$"] == "2 silent",
  tostring(rule_for["^org\\.example\\.Editor$"]))
check("single-leaf workspaces get a rule too", rule_for["^org\\.example\\.Browser$"] == "1 silent",
  tostring(rule_for["^org\\.example\\.Browser$"]))
check("an opted-out leaf gets no rule", rule_for["^org\\.example\\.ChatB$"] == nil)
check("the scratchpad class gets no rule", rule_for["^org\\.example\\.Terminal$"] == nil)

-- Manual resize: the user drags a border, the compositor reports the new box, and the layout has to
-- turn that into a new split ratio instead of writing its own cell back over it.
local resized_placed, resized_states = {}, {}
local resized_targets = targets_for(classes, 2, resized_placed, resized_states)
recalculate(resized_targets)
local pair_before = resized_placed[classes[1]].w + GAP + resized_placed[classes[2]].w
local editor_before = resized_placed[classes[3]].w
local sibling_before = resized_placed[classes[2]].w
local widened = math.floor(pair_before * 0.75)

resized_states[classes[1]].box = { x = AREA.x, y = AREA.y, w = widened, h = AREA.h }
recalculate(resized_targets)

check("a manual resize is kept", math.abs(resized_placed[classes[1]].w - widened) <= 2,
  string.format("asked %d, got %d", widened, resized_placed[classes[1]].w))
check("the neighbour gives up the space", resized_placed[classes[2]].w < sibling_before,
  string.format("%d -> %d", sibling_before, resized_placed[classes[2]].w))
check("the untouched split is untouched", resized_placed[classes[3]].w == editor_before,
  string.format("%d vs %d", editor_before, resized_placed[classes[3]].w))
check("cells stay disjoint after a resize", pairwise_disjoint({
  resized_placed[classes[1]], resized_placed[classes[2]], resized_placed[classes[3]],
}))
check("cells stay inside the area after a resize",
  inside(resized_placed[classes[1]], AREA) and inside(resized_placed[classes[2]], AREA)
    and inside(resized_placed[classes[3]], AREA))

--------------------------------------------------------------------------- parked assembly

-- A built-in-layout workspace is assembled out of sight: until apply leaves this session's flag, its
-- windows' rules send them to the hidden park, and the rules to the workspace itself are registered but
-- disabled, ready for apply to switch over. With the flag, a reload registers only the normal rules.
local parked_fixture = [[
return {
  ["version"] = 1,
  ["mode"] = "external",
  ["scratchpad"] = { { ["app"] = "scratch", ["class"] = "org.example.Scratch", ["rule"] = true } },
  ["workspaces"] = {
    ["3"] = { ["layout"] = "dwindle", ["split"] = "columns", ["children"] = {
      { ["app"] = "a", ["class"] = "org.example.A" },
      { ["app"] = "b", ["class"] = "org.example.B" },
    } },
  },
}
]]
local session = os.getenv("HYPRLAND_INSTANCE_SIGNATURE") or "unknown"
local flag = string.format("%s/assembled-%s-3", state_dir, session)
os.remove(flag)
write_profile(parked_fixture)
load_module()

local by_name = {}
for _, spec in ipairs(window_rules) do
  by_name[spec.name or "?"] = spec
end
local park_a = by_name["omarchy-layout/park/org.example.A"]
local normal_a = by_name["omarchy-layout/org.example.A"]
check("parked: the window goes to the hidden park", park_a ~= nil and park_a.workspace == "special:omarchy-layout-park silent",
  park_a and park_a.workspace or "no park rule")
check("parked: the workspace rule waits disabled", normal_a ~= nil and normal_a.enabled == false)
check("parked: apply can reach both rule sets", #(omarchy_layout_rules.park["3"] or {}) == 2
  and #(omarchy_layout_rules.normal["3"] or {}) == 2)
local scratch = by_name["omarchy-layout/scratchpad/org.example.Scratch"]
check("a scratchpad entry with its own class gets a rule", scratch ~= nil
  and scratch.workspace == "special:scratchpad silent", scratch and scratch.workspace or "no rule")
check("hidden windows never take focus", park_a ~= nil and park_a.no_initial_focus == true
  and park_a.focus_on_activate == false and scratch.no_initial_focus == true
  and scratch.focus_on_activate == false)

local handle_flag = assert(io.open(flag, "w"))
handle_flag:write("assembled\n")
handle_flag:close()
load_module()
by_name = {}
for _, spec in ipairs(window_rules) do
  by_name[spec.name or "?"] = spec
end
check("assembled: a reload registers no park rule", by_name["omarchy-layout/park/org.example.A"] == nil)
check("assembled: the workspace rule is live", by_name["omarchy-layout/org.example.A"] ~= nil
  and by_name["omarchy-layout/org.example.A"].enabled ~= false
  and by_name["omarchy-layout/org.example.A"].workspace == "3 silent")
os.remove(flag)

-- The park is for the login's assembly only: once this session's first apply has ended (it ran on the
-- bare panel, say, and assembled nothing), a load in external mode must not park, flag or no flag.
local applied_flag = string.format("%s/applied-%s", state_dir, session)
local handle_applied = assert(io.open(applied_flag, "w"))
handle_applied:write("applied\n")
handle_applied:close()
load_module()
by_name = {}
for _, spec in ipairs(window_rules) do
  by_name[spec.name or "?"] = spec
end
check("applied: a load after the first apply registers no park rule",
  by_name["omarchy-layout/park/org.example.A"] == nil and #(omarchy_layout_rules.park["3"] or {}) == 0)
check("applied: the workspace rule is live without an assembled flag", by_name["omarchy-layout/org.example.A"] ~= nil
  and by_name["omarchy-layout/org.example.A"].enabled ~= false
  and by_name["omarchy-layout/org.example.A"].workspace == "3 silent")
os.remove(applied_flag)

--------------------------------------------------------------------------- center preset

local center_fixture = [[
return {
  ["version"] = 1,
  ["mode"] = "external",
  ["workspaces"] = {
    ["4"] = {
      ["layout"] = "center",
      ["split"] = "columns",
      ["children"] = {
        { ["app"] = "left", ["class"] = "org.example.Left" },
        { ["app"] = "center", ["class"] = "org.example.Center" },
        { ["app"] = "right", ["class"] = "org.example.Right" },
      },
    },
  },
}
]]
local flag_4 = string.format("%s/assembled-%s-4", state_dir, session)
os.remove(flag_4)
write_profile(center_fixture)
load_module()

local center_rule = nil
for _, rule in ipairs(rules) do
  if tostring(rule.workspace) == "4" then
    center_rule = rule
    break
  end
end
check("center: registers layout = master", center_rule ~= nil and center_rule.layout == "master",
  center_rule and tostring(center_rule.layout) or "no rule")
check("center: registers layout_opts.orientation = center",
  center_rule ~= nil and center_rule.layout_opts ~= nil and center_rule.layout_opts.orientation == "center",
  center_rule and center_rule.layout_opts and center_rule.layout_opts.orientation or "no opts")

by_name = {}
for _, spec in ipairs(window_rules) do
  by_name[spec.name or "?"] = spec
end
local park_c = by_name["omarchy-layout/park/org.example.Center"]
local normal_c = by_name["omarchy-layout/org.example.Center"]
check("center: windows park before assembly", park_c ~= nil and park_c.workspace == "special:omarchy-layout-park silent",
  park_c and park_c.workspace or "no park rule")
check("center: workspace rule waits disabled", normal_c ~= nil and normal_c.enabled == false)
check("center: apply can reach both rule sets", #(omarchy_layout_rules.park["4"] or {}) == 3
  and #(omarchy_layout_rules.normal["4"] or {}) == 3)
local function config_with(key)
  for i = #configs, 1, -1 do
    if configs[i] and configs[i][key] ~= nil then
      return configs[i]
    end
  end
  return nil
end
local master_cfg = config_with("master")
local misc_cfg = config_with("misc")
check("center: module sets master:mfact", master_cfg ~= nil and master_cfg.master.mfact == 0.5,
  master_cfg and tostring(master_cfg.master.mfact) or "no mfact")
check("center: module sets slave_count_for_center_master = 0",
  master_cfg ~= nil and master_cfg.master.slave_count_for_center_master == 0,
  master_cfg and tostring(master_cfg.master.slave_count_for_center_master) or "no slave count")
check("center: module sets master:new_status = slave for drop-at-cursor dragging",
  master_cfg ~= nil and master_cfg.master.new_status == "slave",
  master_cfg and tostring(master_cfg.master.new_status) or "no new_status")
check("launch workspace: module sets misc:initial_workspace_tracking = 1 (one-shot)",
  misc_cfg ~= nil and misc_cfg.misc.initial_workspace_tracking == 1,
  misc_cfg and tostring(misc_cfg.misc.initial_workspace_tracking) or "no initial_workspace_tracking")

local handle_flag_4 = assert(io.open(flag_4, "w"))
handle_flag_4:write("assembled\n")
handle_flag_4:close()
load_module()
by_name = {}
for _, spec in ipairs(window_rules) do
  by_name[spec.name or "?"] = spec
end
check("center assembled: reload registers no park rule", by_name["omarchy-layout/park/org.example.Center"] == nil)
check("center assembled: normal rule is live", by_name["omarchy-layout/org.example.Center"] ~= nil
  and by_name["omarchy-layout/org.example.Center"].enabled ~= false)
os.remove(flag_4)

--------------------------------------------------------------------------- internal mode

write_profile(internal_fixture)
load_module()

local internal_layouts = {}
for _, rule in ipairs(rules) do
  internal_layouts[tostring(rule.workspace)] = rule.layout
end
check("internal: ws 1 falls back to scrolling", internal_layouts["1"] == "scrolling",
  tostring(internal_layouts["1"]))
check("internal: ws 2 falls back to scrolling", internal_layouts["2"] == "scrolling",
  tostring(internal_layouts["2"]))
check("internal: no cells are placed", next((run({ "org.example.ChatA" }, 2))) == nil)

--------------------------------------------------------------------------- live mode

-- From here on the fake compositor reports monitors and records handlers, timers and commands. The
-- mode the workspaces get comes from the enabled monitors; the compiled mode only fills in while the
-- monitors cannot tell.
local monitors = nil
local handlers, timers, execs = {}, {}, {}
hl.get_monitors = function()
  return monitors
end
hl.on = function(event, fn)
  handlers[event] = handlers[event] or {}
  table.insert(handlers[event], fn)
end
hl.timer = function(fn, opts)
  timers[#timers + 1] = { fn = fn, opts = opts }
end
hl.exec_cmd = function(cmd)
  execs[#execs + 1] = cmd
end

local function mon(name, extra)
  local m = { name = name, enabled = true, is_mirror = false }
  for k, v in pairs(extra or {}) do
    m[k] = v
  end
  return m
end

-- A fresh config load: a reload starts a new Lua state, so the handler guard starts empty too.
local function load_live(text, list)
  write_profile(text)
  monitors = list
  omarchy_layout_watch = nil
  handlers, timers, execs = {}, {}, {}
  load_module()
  local layouts = {}
  for _, rule in ipairs(rules) do
    layouts[tostring(rule.workspace)] = rule.layout
  end
  return layouts
end

local live = load_live(fixture, { mon("eDP-1") })
check("live: the panel alone overrides a compiled external", live["1"] == "scrolling", tostring(live["1"]))
check("live: the panel alone places no cells", next((run({ "org.example.Browser" }, 1))) == nil)

live = load_live(internal_fixture, { mon("eDP-1"), mon("DP-3") })
check("live: a dock overrides a compiled internal", live["1"] == "lua:omarchy-layout", tostring(live["1"]))
check("live: a dock places cells", run({ "org.example.Browser" }, 1)["org.example.Browser"] ~= nil)

live = load_live(internal_fixture, { mon("eDP-1"), mon("FALLBACK") })
check("live: FALLBACK is not an external monitor", live["1"] == "scrolling", tostring(live["1"]))
live = load_live(internal_fixture, { mon("eDP-1"), mon("HEADLESS-2") })
check("live: a headless output is not external", live["1"] == "scrolling", tostring(live["1"]))
live = load_live(internal_fixture, { mon("eDP-1"), mon("DP-3", { is_mirror = true }) })
check("live: a mirror is not an output of its own", live["1"] == "scrolling", tostring(live["1"]))
live = load_live(internal_fixture, { mon("eDP-1"), mon("DP-3", { enabled = false }) })
check("live: a disabled monitor does not count", live["1"] == "scrolling", tostring(live["1"]))

live = load_live(fixture, { mon("FALLBACK") })
check("live: with no real monitor the compiled mode holds", live["1"] == "lua:omarchy-layout", tostring(live["1"]))
live = load_live(internal_fixture, {})
check("live: before any monitor exists the compiled mode holds", live["1"] == "scrolling", tostring(live["1"]))

load_live(parked_fixture, { mon("eDP-1") })
by_name = {}
for _, spec in ipairs(window_rules) do
  by_name[spec.name or "?"] = spec
end
check("live: no park on the panel alone", by_name["omarchy-layout/park/org.example.A"] == nil
  and by_name["omarchy-layout/org.example.A"].enabled ~= false)

--------------------------------------------------------------------------- monitor handlers

local function fire(event)
  for _, fn in ipairs(handlers[event] or {}) do
    fn(mon("DP-3"))
  end
end

local function run_timers()
  local pending = timers
  timers = {}
  for _, timer in ipairs(pending) do
    timer.fn()
  end
end

-- Compiled external, docked: a monitor event checks, finds nothing to do.
load_live(fixture, { mon("eDP-1"), mon("DP-3") })
check("handlers: monitor.added is watched", #(handlers["monitor.added"] or {}) == 1)
check("handlers: monitor.removed is watched", #(handlers["monitor.removed"] or {}) == 1)
check("handlers: a reload re-checks (it cancels timers)", #(handlers["config.reloaded"] or {}) == 1)
dofile(module_path)
check("handlers: a module re-run in the same state adds none", #(handlers["monitor.added"] or {}) == 1,
  tostring(#(handlers["monitor.added"] or {})))

fire("monitor.added")
check("handlers: the check is deferred by a oneshot timer", #timers == 1 and timers[1].opts.type == "oneshot"
  and timers[1].opts.timeout >= 1000, timers[1] and tostring(timers[1].opts.timeout) or "no timer")
run_timers()
check("handlers: no sync while the mode is unchanged", #execs == 0, table.concat(execs, "; "))

-- The dock goes: two events within the delay, one check, one sync.
monitors = { mon("eDP-1") }
fire("monitor.removed")
fire("monitor.removed")
check("handlers: one pending check at a time", #timers == 1, tostring(#timers))
run_timers()
check("handlers: a mode change runs mode-sync", #execs == 1 and execs[1] == "omarchy-layout mode-sync --quiet",
  table.concat(execs, "; "))

-- Only FALLBACK left (everything off): the monitors cannot tell, nothing runs.
execs = {}
monitors = { mon("FALLBACK") }
fire("monitor.removed")
run_timers()
check("handlers: no sync when no real monitor is on", #execs == 0, table.concat(execs, "; "))

-- The compiled profile is re-read at check time: once mode-sync rewrote it, the next check is quiet.
monitors = { mon("eDP-1") }
write_profile(internal_fixture)
fire("monitor.added")
run_timers()
check("handlers: a synced profile needs no further sync", #execs == 0, table.concat(execs, "; "))

print(fails == 0 and "ALL PASS" or (fails .. " FAILURES"))
os.exit(fails == 0 and 0 or 1)
