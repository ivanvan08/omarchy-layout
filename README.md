# omarchy-layout

Start and place your base windows at login on an Omarchy desktop (Hyprland 0.56, Lua config).

Windows stay tiled, never floated. The profile describes a tree per workspace: a leaf names an app,
`columns`/`rows` nodes split the work area. Hyprland hands each profiled workspace to a custom Lua
layout, which places every window in the cell the tree gives it. On the internal laptop panel (no
external output enabled) the profile switches those workspaces to Hyprland's built-in `scrolling`
layout with full-size windows instead of pixel cells. The choice follows the monitors that are on now:
docking or undocking switches it without another `apply` (see "Tiling or scrolling").

## Parts

| Path | What it is |
| :--- | :--- |
| `bin/layout` | the `omarchy-layout` CLI and the engine: profile compilation, launching, placement, checks |
| `hypr/omarchy-layout.lua` | the Hyprland custom layout, registered as `lua:omarchy-layout` |
| `manifest.json`, `Service.qml` | a Quickshell service plugin that runs `omarchy-layout apply` once per shell start (repo root, so the repo is itself an installable plugin) |
| `profiles/example.json` | neutral template; your own profile is `profiles/windows.json` (git-ignored) |
| `tests/layout_spec.lua` | hermetic test of the placement rules, no session required |

Requirements: Hyprland 0.55+ with the Lua config parser, Omarchy 4.x, Python 3.9+ (stdlib only).
`lua5.4` is needed only to run the test.

## Install

Two routes; both end with the same three artefacts in place.

**From the shell's plugin manager** (clones the repo and enables it):

```sh
omarchy plugin add https://github.com/ivanvan08/omarchy-layout --enable --yes
```

**From a local checkout** (`./install.sh`), which symlinks instead of cloning:

| Link | Points at |
| :--- | :--- |
| `~/.config/omarchy/plugins/io.github.ivanvan08.layout` | the repo |
| `~/.local/bin/omarchy-layout` | `bin/layout` |
| `~/.config/hypr/omarchy-layout.lua` | `hypr/omarchy-layout.lua` |

It also rescans the shell plugin list and runs `omarchy plugin enable io.github.ivanvan08.layout`.

Then add one line to `~/.config/hypr/hyprland.lua`, next to the other `require`s:

```lua
dofile((os.getenv("HOME") or "") .. "/.config/hypr/omarchy-layout.lua")
```

`dofile` rather than `require` for two reasons: Omarchy's `bootstrap.lua` maps a dotted module name
to a path (`require("hypr.x")` would look for `~/.config/hypr/hypr/x.lua`), and it prunes only the
`default.hypr`, `hypr` and `omarchy.current.theme` prefixes from `package.loaded` on a reload, so a
`require`d module would stay cached and never re-register the layout after `hyprctl reload`.

Reload the compositor config once (`hyprctl reload`) and check that nothing else broke:

```sh
hyprctl configerrors     # must print nothing
```

## Enable is not optional

The shell mounts a third-party `service` plugin only when its id is listed in the `plugins[]` array
of `~/.config/omarchy/shell.json`. `omarchy-shell shell rescanPlugins` only rescans; it does not
enable. Verify with:

```sh
omarchy plugin list --json | jq '.[] | select(.id == "io.github.ivanvan08.layout")'
```

If the service fails to load, the shell says why:

```sh
journalctl --user --since "10 minutes ago" | grep "service plugin load failed"
```

## Profile

`profiles/windows.json` is the hand-edited source of truth and is git-ignored, so a personal app set
never lands in a public repository. Copy the template to start:

```sh
cp profiles/example.json profiles/windows.json
```

Schema:

```json
{
  "version": 1,
  "scratchpad": [
    { "app": "scratch", "class": "org.example.Terminal", "exec": "my-terminal --attach" }
  ],
  "workspaces": {
    "1": { "app": "browser", "class": "org.example.Browser", "exec": "example-browser" },
    "2": {
      "split": "columns",
      "ratios": [0.5, 0.5],
      "children": [
        {
          "split": "columns",
          "ratios": [0.5, 0.5],
          "children": [
            { "app": "chat-a", "class": "org.example.ChatA", "exec": "chat-a" },
            { "app": "chat-b", "class": "org.example.ChatB", "exec": "chat-b" }
          ]
        },
        { "app": "editor", "class": "org.example.Editor", "exec": "editor" }
      ]
    },
    "3": {
      "layout": "center",
      "split": "columns",
      "children": [
        { "app": "notes", "class": "org.example.Notes", "exec": "notes" },
        { "app": "terminal", "class": "org.example.Terminal", "exec": "terminal" },
        { "app": "preview", "class": "org.example.Preview", "exec": "preview" }
      ]
    }
  }
}
```

- **Leaf**: `app` (label for reporting), `class` (the value Hyprland reports for the window, see
  `hyprctl clients -j`), `exec` (shell command to start it), optional `"launch_first": true` (started
  before the other apps, for a slow starter such as Discord with its updater).
- **Internal node**: `split` (`"columns"` or `"rows"`), optional `ratios` (each share of the
  remaining space, equal when omitted), `children` in left-to-right / top-to-bottom order.
- **Top level**: `version`, optional `scratchpad` (list of leaves launched into the scratchpad and
  revealed by the usual `SUPER + S`), `workspaces` (one tree per workspace number).
- **Centre preset**: `"layout": "center"`, `"split": "columns"`, and exactly three leaves in
  `"children"` (`[left, middle, right]`). Optional `"ratios": [s, c, s]` with equal side shares `s`;
  the centre ratio `c` defaults to 0.5.

Placement rules:

- Leaves are matched to live windows by `class`, in tree order.
- A leaf whose app is not running keeps its cell **reserved**: the other windows stay where the
  profile puts them instead of stretching over the gap.
- Windows that are not in the tree fill free cells first, then the right half of the work area, so an
  extra window never overlaps a profiled one.
- Ratios, not pixels: the compositor computes the pixel geometry from the work area, so the same
  profile works on a different monitor or scaling.
- `scratchpad` entries are tracked by the address of the window this tool launched (state file
  `scratchpad.json`), not by class, because a terminal-running app shares its class with every other
  terminal of the same emulator. Give a TUI entry a class of its own and `"rule": true` (for example
  `uwsm-app -- ghostty --class=org.omarchy.mytui -e mytui`) and a window rule sends it to the scratchpad
  before it is ever shown; an `org.omarchy.*` class keeps Omarchy's `terminal` tag
  (`default/hypr/apps/terminals.lua`). An app with a class of its own (the Herdr desktop app is
  `herdr-app`) needs neither the wrapper nor the override.
- Every regular leaf also gets a **window rule** at config load:
  `hl.window_rule({ match = { class = "^<class>$" }, workspace = "<N> silent" })`. The compositor then
  puts the window on its workspace the moment it maps, however late that is, and without moving
  focus. This is what catches apps that map a splash or updater window first and their real window
  much later (Discord): launch-and-move from the CLI would only ever catch the first window. The
  side effect is that **any** new window of that class opens on that workspace; a leaf opts out with
  `"rule": false`. Scratchpad entries get a rule only with `"rule": true`. Rules are registered when the
  config loads, so a profile edit takes effect after `hyprctl reload`. Rules that send a window somewhere
  hidden (the park below, the scratchpad) also set `no_initial_focus` and `focus_on_activate = false`: an
  app Hyprland launched gets an activation token, and a GTK app (ghostty) uses it on start, which showed
  the scratchpad and focused the window despite `silent`.

## CLI

```
omarchy-layout apply                # idempotent: launch what is missing, place everything
omarchy-layout apply --dry-run      # print the plan, change nothing
omarchy-layout apply --verbose      # log launches, placements and the geometry table
omarchy-layout apply --timeout 90   # seconds to wait per window (default 45)
omarchy-layout apply --watch 0      # disable the late-arrival watch (see below)
omarchy-layout plan                 # the same plan, read-only
omarchy-layout status               # each profile window: running or not, on which workspace
omarchy-layout status --compare     # adds expected vs actual rects and the worst delta
omarchy-layout save [workspace]     # overwrite that workspace's node from the live session
omarchy-layout list                 # one line per workspace
omarchy-layout order [workspace]    # bring built-in-layout workspaces to their profile tree
omarchy-layout order --check        # report only, move nothing
omarchy-layout center               # toggle a centred master on the hovered or active window
omarchy-layout center --on          # centre now (idempotent)
omarchy-layout center --off         # restore the layout recorded by the last --on
omarchy-layout mode-sync            # tiling or scrolling to match the monitors on now (run on monitor changes)
```

`apply` does five things, and only the first one launches anything:

1. launches every profile window that is not running, targeting a workspace the window does not
   choose by itself: it waits for the window's `openwindow` event on the Hyprland socket and moves it,
2. re-places profile windows that are already running on the wrong workspace,
3. keeps watching the event stream until it has been quiet for `--watch` seconds (at most
   `--watch-cap`) and places **late arrivals**: some apps, Electron ones especially, map a splash
   window first and remap the real one afterwards, and a remap is a fresh event on whatever workspace
   is current at that moment. Without this phase such a window stays wherever it happened to open,
4. keeps **built-in-layout workspaces in their profile tree** (see below) after every arrival or
   departure during that watch,
5. compiles the profile and re-asserts the workspace rules, then reports the geometry diff.

A lock file (`~/.local/state/omarchy/layout/apply.lock`) makes concurrent runs impossible: `apply` is
started both by the compositor's autostart and by the shell service, and two runs could otherwise
double-launch an app. A second run prints `another apply is already running` and exits 0.

It exits non-zero when a window did not appear or could not be moved, so a wrapper or the service log
can tell a clean run from a partial one.

`save` reads the tiled windows of a workspace (the focused one by default), sorts them, writes them
back as that workspace's tree with ratios derived from the live geometry, and always writes
`profiles/windows.json`. It is the fastest way to grow a profile from a session that already looks
right.

Environment overrides:

| Variable | Effect |
| :--- | :--- |
| `OMARCHY_LAYOUT_PROFILE` | profile file to read (default: `profiles/windows.json`, else `profiles/example.json`) |
| `OMARCHY_LAYOUT_STATE` | state directory (default `~/.local/state/omarchy/layout`) |
| `OMARCHY_LAYOUT_FAKE_MONITORS` | comma-separated monitor names, to test the internal-panel branch without unplugging anything (`FALLBACK` and `HEADLESS-*` count as no monitor, as live) |
| `OMARCHY_LAYOUT_LAUNCH_TIMEOUT` | default for `--timeout` |
| `OMARCHY_LAYOUT_WATCH` | default for `--watch` (seconds of quiet before the late-arrival watch stops) |
| `OMARCHY_LAYOUT_WATCH_CAP` | default for `--watch-cap` (hard limit for that watch) |
| `OMARCHY_LAYOUT_PARK_CAP` | how long a parked workspace waits for its slowest window, seconds (default 300) |

State lives in `~/.local/state/omarchy/layout/`: `profile.lua` (compiled from the profile JSON),
`scratchpad.json`, `assembled-<session>-<workspace>` and `applied-<session>` (see "Assembly out of
sight"), `last-apply` (ISO timestamp written by every run, including the automatic one) and `log` (one
line per run).

## How it is wired to Hyprland

The Lua module registers the layout and attaches it to the profiled workspaces:

```lua
hl.layout.register("omarchy-layout", { recalculate = function(ctx) ... end })
hl.workspace_rule({ workspace = N, layout = "lua:omarchy-layout" })
```

`recalculate` receives `ctx.area` (the work area) and `ctx.targets` (the workspace's tiled windows) and
calls `target:place(ctx:split(box, side, ratio))` per window: Hyprland subtracts gaps and reserved
space itself, so the module only deals in boxes.

`apply` also writes the rule into `~/.local/state/omarchy/workspace-layouts/<workspace>.lua`, the file
Omarchy loads on every config load. Both mechanisms are kept in sync because a rule registered at
runtime does not move a workspace that already exists: the layout of a workspace is fixed when the
workspace is created. Files left there by an older tool otherwise win and hand the workspace `dwindle`
or `scrolling`. Layout files are persisted only when running the default profile; with
`OMARCHY_LAYOUT_PROFILE` set, rules apply at runtime only so temporary probe runs leave no files behind.
When persisting, `apply` removes stale layout files carrying its header for workspaces no longer in the
profile, and a file holding exactly the centred-mode rule with no header (what the version that persisted
`omarchy-layout center` wrote); unrelated files, such as Omarchy's layout toggles or our own centre preset
(the same rule plus the header), are left untouched.

### Tiling or scrolling

The mode is `external` (the profile's tiling) when any enabled output other than the laptop panel
(`eDP-*`, `LVDS-*`, `DSI-*`) shows workspaces of its own, and `internal` (`scrolling`) with the panel
alone. Hyprland's `FALLBACK` output, headless outputs, mirrors and disabled monitors do not count; with
none of the rest enabled the monitors cannot tell, and the last compiled mode stays.

`apply` decides the mode when it starts, and at login that is often before the dock's output is
enabled; left alone, a docked session would come up in `scrolling`, and the persisted workspace-layout
files would bring it back on every config reload. So the mode is kept in step with the monitors:

- the Lua module reads the live monitors (`hl.get_monitors()`) for the workspace rules it registers at
  config load, for the placement and for the park;
- its handlers for `monitor.added`, `monitor.removed`, `config.reloaded` and `hyprland.start` check the
  live mode against the compiled one 1.5 s after the event (a removal is reported mid-teardown, and
  laptop-display-auto turns the panel off a moment after the dock appears), and run
  `omarchy-layout mode-sync --quiet` when the two differ;
- `mode-sync` rewrites the compiled profile, re-asserts the workspace rule of every profile workspace and
  rewrites the workspace-layout files for the live mode, logging `mode-sync mode=<mode>`. It takes no
  lock and is a no-op when the compiled mode already matches;
- `apply` runs the same sync when it finishes, in case the monitors changed while it ran.

## Startup

There are two launch points, and both are wanted:

- **The compositor's own autostart**, which is the fast path. Add to `~/.config/hypr/autostart.lua`:

  ```lua
  o.launch_on_start("bash -c 'sleep 1 && ~/.local/bin/omarchy-layout apply --quiet'")
  ```

  This runs as soon as the Hyprland config is loaded, before the shell exists, so the windows come up
  as early as the session allows. `apply` is idempotent and locked, so the second launch point costs
  nothing.
- **The shell service** (`Service.qml`), which is the safety net: it waits for the first Hyprland raw
  event (or 1 s, whichever comes first) and runs `omarchy-layout apply` once per shell start. It picks
  up whatever the autostart missed, including windows that arrived late.

The root type of `Service.qml` is `Item`, not `Service`: a file named `Service.qml` whose root is
`Service` inherits from itself and the shell refuses it with `Service is instantiated recursively`.
First-party services are plain `Item`s too (`plugins/services/battery/Service.qml`).

## Troubleshooting

- **A window sits on the wrong workspace right after login.** Check that its leaf has no
  `"rule": false` and that the class in the profile is exactly what `hyprctl clients -j` reports: the
  window rule matches the class exactly. After editing the profile, `hyprctl reload` re-registers the
  rules. The late-arrival watch is the second line of defence; the log says when it fired:

  ```sh
  grep "late arrival placed" ~/.local/state/omarchy/layout/log
  ```
- **Something launched twice at login.** Two applies can both look for a missing window; the lock file
  exists to prevent that. If you see it, check that only one `apply` is in flight and that
  `~/.local/state/omarchy/layout/apply.lock` is not stale (it is ignored after 5 minutes).
- **Nothing happens at login.** Check the three links exist, that `hyprctl configerrors` is empty, that
  the plugin id is in `shell.json` `plugins[]`, and that `omarchy-layout apply` works when run by hand.
- **`hyprctl dispatch <name>` does not work.** Under the Lua parser the argument is wrapped as
  `hl.dispatch(<argument>)`, so a legacy dispatcher name is a syntax error and Hyprland shows an error
  overlay. Pass an `hl.dsp.*` expression instead:

  ```sh
  hyprctl dispatch 'hl.dsp.window.move({ window = "address:0x...", workspace = "2", follow = false })'
  hyprctl eval 'hl.dispatch(hl.dsp.window.move({ window = "address:0x...", workspace = "2" }))'  # equivalent
  ```

- **A dispatched call returns `ok` but nothing happened.** Both forms above report `ok` even when the
  call was a no-op. Verify the result (`hyprctl clients -j`) instead of trusting the reply.
- **Window addresses differ between tools.** `.socket2.sock` prints them without the `0x` prefix,
  `hyprctl clients -j` prints them with it. Compare normalised addresses.
- **`hyprctl keyword` is a silent no-op** under the Lua parser: it returns success and changes
  nothing.
- **A workspace keeps its old layout.** Rules apply when the workspace is created; move its windows out
  and back, or reload the config, to have it pick up the rule. The layout name a workspace reports
  can lag behind the layout actually computing the geometry, so compare rects
  (`omarchy-layout status --compare`), not names.
- **Check state by hand:**

  ```sh
  hyprctl workspaces -j | jq -r '.[] | "\(.id) \(.tiledLayout)"'
  hyprctl clients -j | jq -r '.[] | "\(.workspace.id) \(.class) \(.at) \(.size)"'
  omarchy-layout status --compare
  jq -R . ~/.local/state/omarchy/layout/last-apply
  ```

## Optional: launcher menu entry

To re-apply the layout from the Omarchy menu, add this to
`~/.config/omarchy/extensions/omarchy-menu.jsonc` (it hot-reloads on save):

```jsonc
  "layout": { "label": "Window layout" },
  "layout.apply": {
    "label": "Re-apply base windows",
    "action": "omarchy-layout apply",
    "description": "Start and place the profile's base windows"
  },
```

The parent is inferred from the dotted id, so `layout` becomes a root entry and `layout.apply` its
child.

## Optional: keybinding

To toggle a centred master on the hovered window (or the active window), add this to `~/.config/hypr/bindings.lua`:

```lua
o.bind("SUPER + ALT + C", "Center window", "omarchy-layout center")
```

Hovering a tiled window and pressing the shortcut switches the workspace to `master` layout with `orientation = "center"`, centers the hovered window at full height, and arranges the remaining windows into side columns. Pressing it again on a side window swaps that window into the centre. The target is the tiled window under the cursor on the cursor's monitor (a shown special workspace wins); hovering a floating window does nothing but notify, and hovering a gap falls back to the focused window. The cursor and the visible workspace are never moved. Workspaces with fewer than three windows keep the empty space (`master:slave_count_for_center_master` is 0), a fourth window stacks under the second and a fifth under the third.

The same command works on the scratchpad: a special workspace is addressed by its **name** (`workspace = "special:scratchpad"`), never by its negative id, which Hyprland would read as the relative form and resolve to another workspace.

The mode is **per session**: the rule goes to the compositor through `hyprctl eval` and nothing is written to `~/.local/state/omarchy/workspace-layouts/`. Those files are read on every config load, so a persisted mode file made a *theme switch* (which runs `omarchy-restart-hyprctl` -> `hyprctl reload`) or `omarchy refresh` put the workspace back into centred mode with no keypress - the reason it is session-only now. Anything a reload brings back has to be in the profile instead; the persistent form of a centred workspace is `"layout": "center"` on a workspace node.

### It is a toggle

`omarchy-layout center` toggles: the second press on the same workspace puts back what was there before
the first one. `--on` and `--off` ask for one direction explicitly.

What ON records, before it changes anything, in `~/.local/state/omarchy/layout/center-<session>-<key>.json`:
the layout name the workspace ran, the window order, and the arrangement as a tree (`node`, the shape
`omarchy-layout save` writes, plus `dwindle_node`, the binary shape dwindle can rebuild). OFF re-registers
the recorded layout and rebuilds the recorded arrangement (park + insert in order for `dwindle`; the custom
provider, `scrolling` and `master` lay themselves out once the rule is back), then deletes the snapshot.
It reports:

| State | Meaning |
| :--- | :--- |
| `restored` | the recorded layout is back and the recorded arrangement was reproduced |
| `restored-partial` | the layout is back but the arrangement could only be partly reproduced (a recorded window closed meanwhile, or dwindle could not build the recorded tree); the log names what is missing |

- OFF never fails hard: a window that closed while the mode was on is dropped from the recorded tree and
  the rest is rebuilt.
- `--on` on a workspace that is already a centred master does nothing; `--off` on a workspace with no
  snapshot does nothing. Both exit 0.
- A workspace that is already a centred master is never recorded, so `SUPER + L` is the way out for one
  you did not create with this command (a profile centre preset, for instance).
- The snapshot is per Hyprland session; `apply` deletes snapshots left by earlier sessions, like the
  `assembled-*` flags. `apply` also deletes a leftover mode file from the version that persisted the mode
  (a file holding exactly the mode rule and no header), so a poisoned file cannot come back at login; a
  profile centre preset (the same rule plus our header) is left alone.
- `apply` at login re-asserts the profile layout for profile workspaces, and its late-arrival watch runs
  for up to `--watch-cap` (60 s by default), rebuilding a profile workspace's tree if it does not match
  the profile. Pressing the toggle inside that window on a profile workspace can therefore be undone by
  apply's own pass; after the watch has gone quiet the toggle owns the session.

### Dragging in centred mode

Windows are ordinary tiled windows, so Hyprland's own drag works on them - with two caveats that are
Hyprland's, not this tool's: a centred master is **sticky** (dropping it where no window is under the
cursor does nothing), and with exactly two windows the single side window always sits on
`master:center_master_fallback` (left), because that is where `centerSlaveColumns` puts the first slave.
Measured on 0.56.2, centred master with three windows (side, centre, side):

| Drag | Result |
| :--- | :--- |
| side window onto the centre | the dragged window becomes the master, the old master takes its side |
| side window onto the other side | the two side windows swap columns |
| centre (master) onto a side window | the side window becomes the master and the dragged one takes that slot |
| centre (master) into a region with no window | nothing (the master stays put) |
| a stacked window (4+) onto the other column's window | the two swap columns |
| a stacked window (4+) into the other column's region | it lands there |
| a stacked window (4+) onto its own column's other window | the two swap slots |
| either window with 2 windows, dropped into the empty side | nothing: the single slave cannot leave the fallback column |

For all of this the module sets `master:new_status = "slave"`, deviating from Omarchy's default
(`"master"`). With Omarchy's value every drop makes the dropped window the master
(`MasterAlgorithm.cpp` sets `BNEWISMASTER` for every drop), so dropping a side window onto the other side
promotes it instead of swapping the two, and a centred master can never be dragged out at all. Both
values were measured on 0.56.2; `"slave"` is the one that makes a drop land where the cursor is. If you
want Omarchy's default back, delete the `new_status` line from `hypr/omarchy-layout.lua`.

Resizing is native in centred mode: `SUPER + RMB` on the centre or on a side column works, and the centre
column keeps its middle (`mfact` changes).

The escape from every caveat is the toggle itself: the second press restores the previous layout, where
dragging is unlimited (dwindle, or whatever the workspace ran before).

Known issue (upstream, not fixed here): Omarchy's own `omarchy-hyprland-workspace-layout-toggle` (bound to `SUPER + L`) names its state file after the workspace **id**, so toggling the layout while a special workspace is shown writes a poisonous `-<id>.lua` (e.g. `-98.lua`) that Hyprland resolves to workspace 1 on every config load. `omarchy-layout center` avoids this; `SUPER + L` on a special workspace does not.

## Launch workspace

A window opens on the workspace its launch was requested on, not on the workspace you have switched to by
the time it appears. Press the Modrinth bind on ws4, jump to ws1 while it starts: the window still opens on
ws4, the screen stays on ws1 and focus does not move.

That is Hyprland's own tracking (`misc:initial_workspace_tracking`), which Omarchy ships off
(`default/hypr/looknfeel.lua` sets `0`); the module turns it on in mode `1`, the one-shot one. The launch
gets a token naming the workspace; the first window that maps with it opens there and uses it up, and an
unused token expires after `misc:initial_workspace_token_timeout` (10 s by default).

Mode `2`, the persistent one, is not usable on Hyprland 0.57.2: its token never expires, every process
the launched app starts inherits it, and it keeps naming the workspace id it was created for even after
Omarchy renumbers that workspace (which it does when a monitor is unplugged and its workspaces join
another monitor's block). Long-lived launchers such as a terminal multiplexer then kept opening windows
on a workspace of the unplugged laptop panel, reachable only by `SUPER + TAB`. The mechanism and its
evidence are described in full in the `launch workspace` section of `hypr/omarchy-layout.lua`. Worth
knowing from the outside:

- an explicit `workspace` window rule still wins, which is why the profile rules and the park rule keep
  their precedence: a profile window goes to its profile workspace whatever the token says;
- the token covers one window: a second window of the same app, an app that maps a splash first, and an
  app that needs longer than the timeout to show anything open wherever you are by then;
- a launch made by a process Hyprland did not exec carries no token. What is planned for per-app control
  and for the app menu is in `LAUNCH-WORKSPACE-FOLLOWUPS.md`.

## Manual resizing

Hyprland has no resize hook for a custom layout: `resizeactive` (the `SUPER + arrow` bindings and the
mouse drag) is implemented per built-in layout, a Lua provider is never asked, and no `layout_msg`
arrives for it. Measured on Hyprland 0.56.2: the same `hl.dsp.window.resize({ relative = true })` that
changes a tiled window's width under `dwindle` does nothing while the workspace runs
`lua:omarchy-layout`.

So a managed workspace is a fixed arrangement: exact cells, no manual resizing. A workspace where
resizing matters is better off under a built-in layout, and the profile can say so per workspace:

```json
"2": { "layout": "dwindle", "split": "columns", "children": [ ... ] }
```

Such a workspace is still launched and targeted by `apply` (the windows go to the workspace, in profile
order), but its geometry belongs to `dwindle` and the layout provider keeps its hands off it. Any
built-in layout name works, `scrolling` included.

### Tree shape on a built-in-layout workspace

A built-in layout decides by itself where a new window goes. On dwindle with Hyprland's defaults
(`dwindle:use_active_for_splits = true`) a window that lands on a workspace with no focused window
splits the window **nearest the cursor**, and `dwindle:force_split` decides which side it takes
(`DwindleAlgorithm.cpp`, Hyprland 0.56.2). When the apps of one workspace arrive at different times,
which is normal at login, the tree is decided by wherever the mouse happened to be.

The tree matters, not only the order: `[[a | b] | c]` and `[a | [b | c]]` both read a, b, c left to
right, but in the first `c` spans a half and in the second `a` does. So `apply` compares **cell
geometry**: it computes the cells dwindle makes for the profile tree (every split at one half, n
children nesting to the right) on the live work area and checks which window sits in which cell,
within 32 px.

- Right cells, wrong windows: they are swapped with `hl.dsp.window.swap({ window, target })`.
- Wrong tree: it is rebuilt. Every window but the first is parked on a hidden special workspace
  (`special:omarchy-layout-park`) and moved back one by one in build order. Before each move the window
  to split is made dwindle's target: the cursor is put inside it when it is not there already, and when
  you have focus on that workspace, focus goes to it (dwindle splits the focused window then). Cursor and
  focus are put back, and a parked window is always returned, even when a step fails.

Building needs `dwindle:use_active_for_splits = true` (otherwise dwindle ignores cursor and focus),
`force_split` 0 or 2 (1 puts every new window first) and a profile whose splits match the cell shapes
(dwindle splits a wide cell side by side, so `rows` in a wide cell cannot be built). Otherwise it reports
`unsupported` and moves nothing.

Only a workspace the run is assembling is touched: one whose window this run launched, or one a window
arrived on or left during the watch. A plain `apply` on a settled desktop does not undo your resizing.
When the run launched one of the workspace's windows itself, the watch holds for the whole
`--watch-cap`, because an app with an updater window (Discord) maps its real window long after the
updater went quiet. A workspace with a window outside the profile is left as you arranged it.

### Centre preset (master layout)

A workspace node with `"layout": "center"` runs Hyprland's built-in `master` layout with
`orientation = "center"`. It places three windows:

- The middle window takes the centre of the screen at full height with width governed by `mfact`
  (default 0.5 of the work area).
- The other two windows are equal columns flanking it on the left and right.
- Windows remain ordinary tiled windows: dragging with `SUPER + LMB` moves and swaps windows
  natively using master's drop logic, and border/keyboard resize (`resizeactive`) works natively.

**Scope of `mfact`**: In Hyprland 0.56.2 `mfact` is global (`master:mfact`); workspace rule
`layout_opts` only parses `orientation`, not `mfact`. Therefore, the module sets global
`master:mfact` from the preset's centre ratio whenever the profile contains a centre preset, and
every workspace running the master layout shares that ratio.

**Assembly out of sight**: Like `dwindle`, a centre preset workspace is assembled out of sight: its
windows wait in `special:omarchy-layout-park` at login. Once all three windows have mapped, `apply`
moves them into the workspace in any order, then fixes window positions with swaps (`plan_swaps` and
`hl.dsp.window.swap({ window, target })`). No cursor or focus moves are made. A settled workspace that
`apply` is not assembling is never touched, so user resizing survives subsequent runs.

### Assembly out of sight

At login a built-in-layout workspace is not built where you can see it. Until `apply` has assembled it
in this Hyprland session, the window rules of its apps send them to the hidden
`special:omarchy-layout-park` (silently, without focus), and the rules to the workspace itself are
registered disabled. Once every leaf has its window there, `apply` moves them in in build order, so
dwindle builds the profile tree; the screen stays on whatever workspace you are on, and an updater or
splash window (Discord's floats: fixed size, no frame) never takes a tile. Then it switches the rules
over through `hyprctl eval` (it shares the config's Lua state; the rule objects are in the global
`omarchy_layout_rules`) and writes `assembled-<HYPRLAND_INSTANCE_SIGNATURE>-<workspace>`, so a config
reload in the same session keeps the normal rules and later windows of those apps open on the workspace
as usual. A slow app does not hold the workspace hidden forever: after `OMARCHY_LAYOUT_PARK_CAP` seconds
(default 300) whatever has arrived is moved in, and a run that ends for any reason moves parked windows
in before it exits. `omarchy-layout order` does the same at once.

The park is for the login's assembly only. When this session's first `apply` ends, whatever the mode it
ran in (on the bare panel it parks nothing), it switches every built-in-layout workspace that is still
unflagged to its normal rules, moves anything parked in, writes the missing `assembled-*` flags and
`applied-<HYPRLAND_INSTANCE_SIGNATURE>`; with that flag no later config load parks a window, so a dock
that comes up after a panel-mode login does not hide the apps you start later. `mode-sync` does not park
either: once the first `apply` has finished, it switches a park rule still live in the compositor to the
workspace and moves parked windows in, unless an `apply` holds the lock.

`omarchy-layout order` runs the same check once, on demand, and prints `ok`, `swapped`, `rebuilt`,
`assembled`, `flushed`, `incomplete`, `foreign`, `unsupported` or `failed` per workspace. It never
launches anything, and a rebuild resets that workspace's split ratios to halves.
`omarchy-layout order --check` only reports (`ok`, `swap`, `rebuild`, `incomplete`, `foreign`) and
exits 1 when something would change.

The layout does learn from a manual geometry change when the host delivers one (`target.box` differing
from the box the layout placed is turned into a new split ratio, and a single-window workspace keeps
the box it was given), which is what makes the provider behave if a future Hyprland build does route
resizing to custom layouts.

## Diagnostics

Lua `print` from the config state does not reach the compositor log, so the layout writes to
`/tmp/omarchy-layout-debug.log` **only while that file exists**:

```sh
touch /tmp/omarchy-layout-debug.log     # turn diagnostics on
rm /tmp/omarchy-layout-debug.log        # turn them off
```

Each line records a recalculation: the work area, the window set, every cell the layout computed,
every ratio it learned, and any layout message the compositor sent.

## Tests

The placement rules are checked hermetically: no session, no compositor, no live state, synthetic app
names and an arbitrary work area.

```sh
OMARCHY_LAYOUT_STATE=$(mktemp -d) lua5.4 tests/layout_spec.lua
```

The test writes a fixture profile into that scratch directory, fakes `ctx.area`, `ctx.targets`,
`ctx:split` and `target:place`, and asserts: every profile window is placed, cells are pairwise
disjoint and inside the work area, the gaps between adjacent cells are exact, a missing app keeps its
cell without shifting the others, a window outside the profile is placed to the right of the profile
block without overlapping, an empty workspace is a no-op, a rule is registered per profile workspace,
and in internal mode the workspaces fall back to `scrolling` with no cells placed. With fake monitors
it checks that the live monitors decide the mode (`FALLBACK`, headless outputs, mirrors and disabled
monitors do not count; with none of the rest the compiled mode holds), and that the monitor handlers
run `mode-sync` once, after a delay, and only when the live mode differs from the compiled one.

The comparison of a built-in-layout workspace with its profile tree has its own hermetic test: the
wrong-tree geometry measured live (it reads in profile order and still needs a rebuild), the right tree,
right cells with wrong windows, a missing and an extra window, the insertion plan and its simulated
cells, which split shapes dwindle can build, and the swap planning over every permutation of four. The
same suite covers the live-mode decision and `mode-sync`: a switch rewrites the compiled profile, the
rules and the layout files, an agreeing mode writes nothing, and an `apply` that started on the panel
syncs when the dock came up during the run.

```sh
python3 -m unittest tests/test_order.py
```

## Uninstall

```sh
./install.sh --uninstall          # removes the three symlinks and disables the plugin
```

Then remove the `dofile(... omarchy-layout.lua)` line from `~/.config/hypr/hyprland.lua` and run
`omarchy-shell shell rescanPlugins`. If you installed through `omarchy plugin add`, use
`omarchy plugin disable io.github.ivanvan08.layout` followed by `omarchy plugin remove`.

## License

MIT.
