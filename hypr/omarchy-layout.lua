-- omarchy-layout: place tiled windows into the cells defined by the compiled profile.
--
-- Source of truth is <repo>/profiles/windows.json, compiled by `omarchy-layout apply` into
-- ~/.local/state/omarchy/layout/profile.lua. This module reads that file on every recalculation,
-- so a new `apply` takes effect without a Hyprland config reload.
--
-- The layout is registered as `lua:omarchy-layout` and enabled per workspace. Workspaces named by
-- the profile get their rule here (at config load) and again from `omarchy-layout apply` (at runtime).
-- On the internal laptop panel alone the workspaces use Hyprland's built-in `scrolling` layout instead,
-- with full-size windows. Which of the two applies is read from the live monitors, not from the mode
-- the profile was compiled for, and a monitor change runs `omarchy-layout mode-sync` to bring the
-- compiled profile and the persisted workspace-layout files along (section "mode follows the monitors").
--
-- Manual resizing: the compositor does not resize tiled windows for a custom layout, the provider
-- does. `target.box` carries the current geometry, so a box that differs from the one this module
-- placed is read as a manual resize and is turned into a new split ratio, which is how dragging a
-- border shrinks the neighbour the way dwindle does. Single-window workspaces have no split to
-- adjust, so there the manual box is kept verbatim.

local STATE_DIR = os.getenv("OMARCHY_LAYOUT_STATE") or (os.getenv("HOME") .. "/.local/state/omarchy/layout")
local PROFILE_PATH = STATE_DIR .. "/profile.lua"
local LAYOUT_NAME = "omarchy-layout"
local LAYOUT_REF = "lua:" .. LAYOUT_NAME
local EPSILON = 2

local function load_profile()
  local chunk = loadfile(PROFILE_PATH)
  if not chunk then
    return nil
  end
  local ok, data = pcall(chunk)
  if not ok or type(data) ~= "table" then
    return nil
  end
  return data
end

local function internal_output(name)
  return name:match("^eDP%-") or name:match("^LVDS%-") or name:match("^DSI%-")
end

-- FALLBACK is the output Hyprland creates while no real monitor is enabled; headless outputs show
-- nothing either. Neither says anything about whether the session is docked.
local function placeholder_output(name)
  return name == "FALLBACK" or name:match("^HEADLESS%-") ~= nil
end

-- "external" with any enabled non-internal output, "internal" with the laptop panel alone, nil while
-- no real output is enabled (the first config load runs before any monitor exists). Mirrors are not
-- outputs of their own. bin/layout's live_mode() decides the same way; the two must agree, or the
-- monitor handlers below would keep asking for a sync that changes nothing.
local function live_mode()
  if not (hl and hl.get_monitors) then
    return nil
  end
  local ok, monitors = pcall(hl.get_monitors)
  if not ok or type(monitors) ~= "table" then
    return nil
  end
  local seen = false
  for _, monitor in ipairs(monitors) do
    local name = tostring(monitor.name or "")
    if monitor.enabled ~= false and not monitor.is_mirror and not placeholder_output(name) then
      if not internal_output(name) then
        return "external"
      end
      seen = true
    end
  end
  return seen and "internal" or nil
end

-- The live mode, or the compiled one while the monitors cannot tell.
local function effective_mode(profile)
  return live_mode() or (profile or {}).mode
end

-- Diagnostics are off unless the file exists (`touch /tmp/omarchy-layout-debug.log`). Lua `print` from
-- the config state does not reach the compositor log, so this file is the only channel for it.
local DEBUG_PATH = "/tmp/omarchy-layout-debug.log"
local debug_on = nil

local function dbg(fmt, ...)
  if debug_on == nil then
    local probe = io.open(DEBUG_PATH, "r")
    debug_on = probe ~= nil
    if probe then
      probe:close()
    end
  end
  if not debug_on then
    return
  end
  local handle = io.open(DEBUG_PATH, "a")
  if not handle then
    return
  end
  local ok, text = pcall(string.format, fmt, ...)
  handle:write(tostring(ok and text or fmt), "\n")
  handle:close()
end

local function box_differs(a, b)
  if not a or not b then
    return false
  end
  return math.abs((a.x or 0) - (b.x or 0)) > EPSILON
    or math.abs((a.y or 0) - (b.y or 0)) > EPSILON
    or math.abs((a.w or 0) - (b.w or 0)) > EPSILON
    or math.abs((a.h or 0) - (b.h or 0)) > EPSILON
end

local function clamp(value, low, high)
  if value < low then
    return low
  end
  if value > high then
    return high
  end
  return value
end

-- Manual geometry the user created, keyed by a stable path so it survives windows opening and
-- closing: ratios[path][child] changes a split, boxes[path] pins a leaf that has no split to change.
local manual = { ratios = {}, boxes = {} }
-- Key -> box this module last placed, so a different box can be recognised as a manual change.
local placed_box = {}
-- Target -> where it came from in the tree, for the next recalculation to attribute a change.
local origin = {}
-- The work area the manual geometry was measured against; a different area invalidates it.
local last_area = nil
-- The window set the last placement was computed for. A change here re-lays the workspace out
-- legitimately, so boxes that differ are the layout's own doing, not a manual resize.
local last_signature = nil

local function signature(ctx)
  local parts = {}
  for i, target in ipairs(ctx.targets) do
    local window = target.window
    parts[i] = (window and window.class) or "?"
  end
  return table.concat(parts, ",")
end

local function target_key(workspace, target)
  -- `index` is the host's stable slot for the target; the class is the fallback for a host that does
  -- not expose it yet. Keys must never collide, or one window's box would be read as another's.
  local slot = target.index
  if slot == nil then
    local window = target.window
    slot = (window and window.class) or "?"
  end
  return string.format("%s#%s", tostring(workspace), tostring(slot))
end

-- Places the leaf whose class matches an unplaced target into `box`.
-- `owner` describes the split this box came from, which is what a manual resize changes; it is nil
-- for a workspace whose tree is a single leaf, where there is no split to adjust.
-- A leaf with no matching window leaves its box free, so an unrelated window can use it.
local function place_node(ctx, node, path, box, used, free, owner)
  if node.class then
    for _, target in ipairs(ctx.targets) do
      local window = target.window
      if window and not used[target] and window.class == node.class then
        local pinned = manual.boxes[path]
        if pinned then
          target:set_box(pinned)
          dbg("[leaf] %s PINNED %d,%d %dx%d", path, pinned.x, pinned.y, pinned.w, pinned.h)
          origin[target] = { path = path, box = pinned, split = owner }
        else
          target:place(box)
          dbg("[leaf] %s box=%d,%d %dx%d owner=%s/%s", path, box.x, box.y, box.w, box.h,
            owner and owner.path or "-", owner and tostring(owner.child) or "-")
          origin[target] = { path = path, box = box, split = owner }
        end
        used[target] = true
        return
      end
    end
    free[#free + 1] = { path = path, box = box, split = owner }
    return
  end

  local children = node.children or {}
  local count = #children
  if count == 0 then
    free[#free + 1] = { path = path, box = box, split = owner }
    return
  end

  local ratios = node.ratios or {}
  local overrides = manual.ratios[path] or {}
  local vertical = node.split == "rows"
  local rest = box

  for i = 1, count do
    local fraction = 1 / (count - i + 1)
    if ratios[i] then
      local sum = 0
      for j = i, count do
        sum = sum + (ratios[j] or 0)
      end
      if sum > 0 then
        fraction = ratios[i] / sum
      end
    end

    local part, remaining
    if i < count then
      local share = overrides[i] or fraction
      -- `split(box, side, ratio)` cuts the axis at `ratio` and returns the `side` of the cut, so both
      -- halves are asked for with the same ratio. Passing `1 - ratio` for the second half is only
      -- correct at 0.5 and silently wrong for every other split.
      part = ctx:split(rest, vertical and "top" or "left", share)
      remaining = ctx:split(rest, vertical and "bottom" or "right", share)
    else
      part = rest
      remaining = nil
    end

    local child_path = string.format("%s/%d", path, i)
    place_node(ctx, children[i], child_path, part, used, free, {
      path = path,
      child = i,
      rest = rest,
      vertical = vertical,
    })

    rest = remaining
  end
end

local function workspace_of(ctx)
  for _, target in ipairs(ctx.targets) do
    local window = target.window
    if window and window.workspace then
      return tostring(window.workspace.id)
    end
  end
  return nil
end

-- Reads a box the user produced and turns it into a ratio for the split that owns it.
local function learn_manual_geometry(workspace, ctx)
  for _, target in ipairs(ctx.targets) do
    local key = target_key(workspace, target)
    local current = target.box
    local previous = placed_box[key]
    local trace = origin[target]
    if current and previous and box_differs(current, previous) and trace then
      if trace.split then
        local span = trace.split.vertical and (trace.split.rest.h or 0) or (trace.split.rest.w or 0)
        local got = trace.split.vertical and (current.h or 0) or (current.w or 0)
        if span > 0 then
          local share = clamp((got + 12) / (span + 12), 0.05, 0.95)
          manual.ratios[trace.split.path] = manual.ratios[trace.split.path] or {}
          manual.ratios[trace.split.path][trace.split.child] = share
        end
      else
        manual.boxes[trace.path] = { x = current.x, y = current.y, w = current.w, h = current.h }
      end
    end
  end
end

local function place_leftovers(ctx, placed, free)
  local pending = {}
  for _, target in ipairs(ctx.targets) do
    if not placed[target] and target.window then
      pending[#pending + 1] = target
    end
  end
  if #pending == 0 then
    return
  end

  local cell = 1
  local slot = free[cell]
  local total = #pending

  for i, target in ipairs(pending) do
    if not slot then
      return
    end
    local pending_left = total - i + 1
    local cells_left = #free - cell + 1
    local box = slot.box
    if pending_left > cells_left then
      local slots = pending_left - cells_left + 1
      target:place(ctx:split(box, "left", 1 / slots))
      box = ctx:split(box, "right", 1 / slots)
      slot.box = box
    else
      target:place(box)
      cell = cell + 1
      slot = free[cell]
    end
  end
end

local function recalculate(ctx)
  local profile = load_profile()
  if not profile or effective_mode(profile) == "internal" then
    return
  end

  local workspace = workspace_of(ctx)
  if not workspace then
    return
  end
  local tree = (profile.workspaces or {})[workspace]
  if not tree then
    return
  end

  -- A workspace may opt out of the managed layout (`"layout": "dwindle"`), in which case this
  -- provider must keep its hands off it: Hyprland offers no resize hook for a custom layout, and a
  -- workspace where manual resizing matters belongs to a built-in one.
  if tree.layout then
    return
  end

  -- A different work area (monitor change, scaling) invalidates every manual ratio measured before.
  local area_changed = last_area and box_differs(last_area, ctx.area) or false
  if area_changed then
    manual.ratios, manual.boxes = {}, {}
  end
  last_area = { x = ctx.area.x, y = ctx.area.y, w = ctx.area.w, h = ctx.area.h }

  local current_signature = signature(ctx)
  if current_signature ~= last_signature then
    -- Windows appeared or disappeared: the workspace is being laid out again, and a pinned single
    -- window would now overlap its new neighbour. Split ratios survive, pins do not.
    manual.boxes = {}
  else
    learn_manual_geometry(workspace, ctx)
  end
  last_signature = current_signature

  local function show(box)
    return box and string.format("%d,%d %dx%d", box.x, box.y, box.w, box.h) or "nil"
  end
  dbg("[recalc] ws=%s area=%s targets=%d sig=%s", workspace, show(ctx.area), #ctx.targets, current_signature)
  for path, ratios in pairs(manual.ratios) do
    for child, share in pairs(ratios) do
      dbg("[recalc] override %s child %s = %.3f", path, tostring(child), share)
    end
  end
  for _, target in ipairs(ctx.targets) do
    local window = target.window
    dbg("[recalc]   target index=%s class=%s box=%s", tostring(target.index),
      window and tostring(window.class) or "nil", show(target.box))
  end

  origin = {}
  local used = {}
  local free = {}
  place_node(ctx, tree, "root", ctx.area, used, free)

  -- Record what this pass produced, so the next one can tell a manual change from its own output.
  for _, target in ipairs(ctx.targets) do
    local trace = origin[target]
    if trace then
      placed_box[target_key(workspace, target)] = trace.box
    end
  end

  local leftovers = {}
  for _, target in ipairs(ctx.targets) do
    if not used[target] and target.window then
      leftovers[#leftovers + 1] = target
    end
  end
  if #leftovers == 0 then
    return
  end

  if #free == 0 then
    -- Every profile cell is taken and there are more windows: halve the area, keep the profile
    -- tree on the left, give the right half to the extra windows.
    used = {}
    free = {}
    local left = ctx:split(ctx.area, "left", 0.5)
    local right = ctx:split(ctx.area, "right", 0.5)
    place_node(ctx, tree, "root", left, used, free)
    free[#free + 1] = { path = "leftover", box = right }
    for _, target in ipairs(ctx.targets) do
      local trace = origin[target]
      if trace then
        placed_box[target_key(workspace, target)] = trace.box
      end
    end
  end

  place_leftovers(ctx, used, free)
end

-- Guarded: a config reload re-runs this file, and a duplicate registration must not surface as an
-- error overlay. Registration is by name, so re-running it is harmless.
pcall(hl.layout.register, LAYOUT_NAME, {
  recalculate = recalculate,
  -- Resize and move intents would reach a custom layout as messages; none arrive on Hyprland 0.56.2.
  -- The diagnostics file records any that do.
  layout_msg = function(_ctx, msg)
    dbg("[layout_msg] %s", tostring(msg))
    return false
  end,
})

-- Wire the workspaces named by the profile so that a config reload is enough after an apply. The mode
-- is the live one: a reload after a dock connect must not bring back the panel's scrolling layout just
-- because the profile was last compiled on the panel.
local profile = load_profile()
local load_mode = effective_mode(profile)
for workspace, node in pairs((profile or {}).workspaces or {}) do
  local layout = (node or {}).layout
  local opts = nil
  if layout == "center" then
    layout = "master"
    opts = { orientation = "center" }
  elseif not layout then
    layout = (load_mode == "internal") and "scrolling" or LAYOUT_REF
  end
  local spec = { workspace = tostring(workspace), layout = layout }
  if opts then
    spec.layout_opts = opts
  end
  hl.workspace_rule(spec)
end

-- Master options: in Hyprland 0.56.2 master options are global.
-- * slave_count_for_center_master = 0 keeps orientation = "center" centred with 1 or 2 windows,
--   leaving the sides empty (otherwise Hyprland falls back to left/right below 3 windows).
-- * mfact is the centre column's share: the profile's centre preset ratio, else 0.5.
-- * new_status = "slave" deviates from Omarchy's default ("master") on purpose. With "master" every
--   dragged window becomes the master (MasterAlgorithm.cpp:68 makes BNEWISMASTER true for every drop),
--   so dropping the centred window onto a side does nothing and dropping a side window onto the other
--   side promotes it instead of swapping the two. With "slave" a drop lands where the cursor is: onto
--   the master box -> becomes master; onto another window -> that slot; the master itself stays put
--   when dropped into an empty region (master is sticky). Measured on 0.56.2, see README.
local function find_center_mfact(p)
  for _, node in pairs((p or {}).workspaces or {}) do
    if (node or {}).layout == "center" then
      local ratios = node.ratios
      if ratios and type(ratios) == "table" and #ratios == 3 then
        local total = (ratios[1] or 0) + (ratios[2] or 0) + (ratios[3] or 0)
        if total > 0 then
          return (ratios[2] or 0) / total
        end
      end
      return 0.5
    end
  end
  return 0.5
end

local center_mfact = find_center_mfact(profile)
if hl and hl.config then
  pcall(hl.config, {
    master = {
      slave_count_for_center_master = 0,
      new_status = "slave",
      mfact = center_mfact,
    },
  })
end

-- --------------------------------------------------------------------------- launch workspace
-- A window belongs on the workspace its launch was asked for, not on whichever workspace the user has
-- switched to by the time it maps. Press the Modrinth bind on ws4, jump to ws1 before the window shows
-- up: the window still opens on ws4, the screen stays on ws1 and focus does not move.
--
-- Hyprland has exactly that mechanism, and Omarchy turns it off (default/hypr/looknfeel.lua sets
-- misc.initial_workspace_tracking = 0). Every exec through the compositor gets HL_INITIAL_WORKSPACE_TOKEN
-- in its environment, naming the workspace that was active at exec time (0.57.2 Executor.cpp:145-171).
-- When a window maps with that token in its environment, the token's workspace becomes the requested
-- one with `silent` set (Window.cpp:1194-1224): no workspace change, no focus, focus put back on the
-- previously focused window (measured on 0.56.2). An explicit `workspace` window rule still wins over
-- the token, so the profile rules below and the park rule keep their precedence.
--
-- Mode 1 (one-shot), not 2 (persistent). On 0.57.2 a mode-2 token never expires (its lifetime is 1337
-- months, Executor.cpp:165), its variable is inherited by every descendant of the launched process, and
-- it names a workspace id that is re-synced only when its first window is moved (Window.cpp:426-448),
-- never when Omarchy renumbers the workspace (`change_id` when a monitor goes and its workspaces join
-- another monitor's block). Long-lived launchers kept it for the whole session - herdr-app, herdr-core
-- and every shell they spawned were measured carrying one from login, when the laptop panel showed
-- workspace 41 - so after the panel's workspaces were merged away every window started from those shells
-- recreated workspace 41, on a monitor that SUPER+N cannot reach. A mode-1 token is removed by the first
-- window that maps with it (Window.cpp:1212-1213) and expires after misc:initial_workspace_token_timeout
-- (10 s by default, config/values/ConfigValues.cpp:596), so a stale id cannot outlive the launch.
--
-- Exec-once commands get no token (Executor.cpp:149), so what Hyprland's own autostart starts - the
-- shell, the bar - cannot pin its children to the login workspace.
--
-- Known limits: the token covers one window. A second window of the same app, and an app that takes
-- longer than the timeout to show its first one (or maps a throwaway splash first), open wherever the
-- user is by then; profile windows are not affected, their `workspace` rule places them. A launch made
-- by a process Hyprland did not exec - the Omarchy app menu runs its commands in the shell - has no
-- token to carry.
if hl and hl.config then
  pcall(hl.config, {
    misc = {
      initial_workspace_tracking = 1,
    },
  })
end

-- Send every profile window to its workspace at map time, `silent` so focus and the visible workspace
-- stay where the user is. A compositor rule has no timing to lose, unlike launch-and-move.
--
-- Workspaces that run a built-in layout (`"layout": "dwindle"`) are assembled out of sight first: until
-- `omarchy-layout apply` has put this session's windows in place, their rules send them to a hidden
-- special workspace, and apply moves them in in the order the layout needs. dwindle builds its tree
-- from arrival order, and apps arrive whenever they are ready (Discord after its updater window), so
-- placing them directly would leave the tree to chance. apply then switches the rules over and leaves a
-- per-session flag, so a config reload does not hide windows again. The park is for the login's assembly
-- only: once this session's first apply has ended, in whatever mode, it leaves `applied-<session>`, and
-- no later load parks anything (a dock that comes up after a panel-mode login must not hide later apps).
--
-- Scratchpad entries get a rule only with "rule": true, for a class of their own: a shared terminal
-- class would drag every terminal into the scratchpad. A leaf can opt out with "rule": false.
--
-- Windows sent somewhere hidden (the park, the scratchpad) also must not take focus: an app launched by
-- Hyprland gets an activation token, and a GTK app such as ghostty uses it on start, which made Hyprland
-- show the special workspace and focus the window although the rule said `silent` (measured on 0.56.2).
local HIDDEN = { no_initial_focus = true, focus_on_activate = false }
local PARK = "special:omarchy-layout-park"
local SESSION = os.getenv("HYPRLAND_INSTANCE_SIGNATURE") or "unknown"

local function regex_escape(text)
  return (text:gsub("[%^%$%(%)%.%[%]%*%+%-%?%{%}%|\\]", "\\%0"))
end

local function leaves_of(node, out)
  if node.class then
    out[#out + 1] = node
    return out
  end
  for _, child in ipairs(node.children or {}) do
    leaves_of(child, out)
  end
  return out
end

local function assembled(workspace)
  local handle = io.open(string.format("%s/assembled-%s-%s", STATE_DIR, SESSION, workspace), "r")
  if handle then
    handle:close()
    return true
  end
  return false
end

local function session_applied()
  local handle = io.open(string.format("%s/applied-%s", STATE_DIR, SESSION), "r")
  if handle then
    handle:close()
    return true
  end
  return false
end

local function add_rule(spec)
  local ok, rule = pcall(hl.window_rule, spec)
  return ok and rule or nil
end

-- Global on purpose: `hyprctl eval` runs in this same Lua state, which is how apply switches the rules of
-- an assembled workspace from park to normal without a config reload.
omarchy_layout_rules = { park = {}, normal = {} }

local applied = session_applied()
for workspace, node in pairs((profile or {}).workspaces or {}) do
  local ws = tostring(workspace)
  local hidden = (node or {}).layout ~= nil and load_mode ~= "internal" and not applied and not assembled(ws)
  omarchy_layout_rules.park[ws], omarchy_layout_rules.normal[ws] = {}, {}
  for _, leaf in ipairs(leaves_of(node or {}, {})) do
    if leaf.rule ~= false then
      local match = { class = "^" .. regex_escape(leaf.class) .. "$" }
      local normal = add_rule({
        name = "omarchy-layout/" .. leaf.class,
        enabled = not hidden,
        match = match,
        workspace = ws .. " silent",
      })
      table.insert(omarchy_layout_rules.normal[ws], normal)
      if hidden then
        local park = add_rule({
          name = "omarchy-layout/park/" .. leaf.class,
          match = match,
          workspace = PARK .. " silent",
          no_initial_focus = HIDDEN.no_initial_focus,
          focus_on_activate = HIDDEN.focus_on_activate,
        })
        table.insert(omarchy_layout_rules.park[ws], park)
      end
    end
  end
end

for _, entry in ipairs((profile or {}).scratchpad or {}) do
  if entry.rule == true and entry.class then
    add_rule({
      name = "omarchy-layout/scratchpad/" .. entry.class,
      match = { class = "^" .. regex_escape(entry.class) .. "$" },
      workspace = "special:scratchpad silent",
      no_initial_focus = HIDDEN.no_initial_focus,
      focus_on_activate = HIDDEN.focus_on_activate,
    })
  end
end

-- --------------------------------------------------------------------------- mode follows the monitors
-- Tiling or scrolling is decided by the monitors that are on now. `apply` compiles the mode it sees when
-- it starts, and at login that is often before the dock's output is enabled: the session then came up
-- docked with the panel's scrolling rules, persisted in Omarchy's workspace-layout files, which every
-- config reload re-asserted. So every monitor change checks the live mode against the compiled one and,
-- when they differ, runs `omarchy-layout mode-sync`, which rewrites the compiled profile, the live
-- workspace rules and the workspace-layout files.
--
-- The check waits SYNC_DELAY_MS: Hyprland reports a removal from inside the monitor's teardown, and
-- laptop-display-auto disables the panel a moment after the dock appears, so the monitor list settles
-- only after the event. A config reload cancels every pending timer (ConfigManager.cpp:680), and the
-- reload laptop-display-auto runs after a dock connect lands in that window, so a reload checks again.
-- hyprland.start covers the monitors that were there before the handlers existed.
--
-- A reload starts a fresh Lua state with no handlers (ConfigManager.cpp:688-694), so registering them
-- here on every load is how Omarchy's own modules do it (monitor-workspaces.lua). `hyprctl eval` runs
-- in the same state, though, and the guard keeps a module re-run there from registering a second set.
local SYNC_DELAY_MS = 1500

if hl and hl.on and hl.timer and hl.exec_cmd and not omarchy_layout_watch then
  omarchy_layout_watch = { pending = false }

  local function check_mode()
    omarchy_layout_watch.pending = false
    local live = live_mode()
    local compiled = (load_profile() or {}).mode
    if live and compiled and live ~= compiled then
      hl.exec_cmd("omarchy-layout mode-sync --quiet")
    end
  end

  -- One pending check at a time: a dock connect reports several monitors within the delay.
  local function schedule_check()
    if omarchy_layout_watch.pending then
      return
    end
    -- A timer that cannot be created must not leave the flag set, or no later change would be checked.
    omarchy_layout_watch.pending = pcall(hl.timer, check_mode, { type = "oneshot", timeout = SYNC_DELAY_MS })
  end

  for _, event in ipairs({ "monitor.added", "monitor.removed", "config.reloaded", "hyprland.start" }) do
    hl.on(event, schedule_check)
  end
end
