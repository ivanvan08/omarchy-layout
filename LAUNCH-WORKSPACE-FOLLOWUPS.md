# Launch workspace: follow-ups, not implemented yet

Today the plugin turns on Hyprland's own launch tracking: `misc:initial_workspace_tracking = 1` (one-shot)
in `hypr/omarchy-layout.lua` (section "launch workspace"). Every exec through the compositor carries
`HL_INITIAL_WORKSPACE_TOKEN`, naming the workspace that was active at exec time, and the first window that
maps with that token opens on that workspace silently: the visible workspace does not change and focus goes
back to the window that had it. The token is used up by that window and expires after
`misc:initial_workspace_token_timeout` (10 s by default). An explicit `workspace` window rule still wins
over the token, which is why the profile rules and the park rule keep their precedence. This file lists
what was deliberately left out of that turn.

Mode 2 (persistent) was used first and dropped: on Hyprland 0.57.2 its token never expires, is inherited
by every descendant of the launched process and keeps a workspace id that Omarchy's renumbering on a
monitor change does not update, so long-lived launchers (herdr-app and the shells it spawned) kept
recreating a workspace of the unplugged laptop panel. Per-app persistence, if wanted back, belongs in the
options below, not in mode 2.

## 1. Per-app enable/disable, CLI level

Goal: keep the behaviour on by default, with a list of apps that must keep opening on the workspace the
user is looking at when they appear (a media player, a launcher that hands off to another process, an app
whose windows belong to the current work).

Sketch, in the shape the rest of the tool already uses:

- profile key `"launch": { "except": ["class-a", "class-b"] }`, validated like the workspace nodes, with a
  `omarchy-layout launch --except add|remove <class>` and `omarchy-layout launch --status` on the CLI;
- the opt-out itself needs no new mechanism: a window rule `workspace = "unset"` for that class clears the
  requested workspace before it is applied (`Window.cpp:2177-2185`: `unset` sets `requestedWorkspace = ""`),
  so the window lands where it would have landed before. The module registers one such rule per excluded
  class, on reload, next to the profile rules it already registers;
- enable-only-for-a-list is not the mirror of that and should not be faked: it would need a rule for every
  other class. If it is wanted, the honest form is a launcher wrapper that pins the workspace at exec time
  (`hl.exec_cmd(cmd, { workspace = "<ws> silent" })`), applied to the binds that should be covered;
- tests: the rule for an excluded class is registered with `workspace = "unset"`, an excluded class is not
  touched by the profile rules, the CLI round-trips the list, and a stale class in the list is harmless.

## 2. The same toggles in a GUI or TUI surface, synced with Omarchy

Goal: reachable the way the rest of the desktop is, in the shell, not only from a terminal.

- the plugin already ships a Quickshell service (`Service.qml`, plugin id `io.github.ivanvan08.layout`);
  a settings panel or a menu page belongs there, next to the existing service, and must not restart the
  shell to apply a change;
- state has to stay in one place: the profile (personal, git-ignored) is the source of truth, the panel
  writes through the CLI, and the module picks the change up on the next config reload. Anything the panel
  keeps in QML must be a cache of the profile, never a second copy;
- Omarchy's own surfaces are the model to copy: `omarchy menu`, `omarchy-shell` panels, `o.bind` entries in
  the app list, and the notification helper for confirmations;
- syncing means: a change made on the CLI shows in the panel without a restart, and the panel does not
  invent settings the CLI cannot express.

## 3. Parsing the app menu list (SUPER + ALT + SPACE)

Goal: every entry the user can launch from the Omarchy app menu is toggleable, including the programs the
user added themselves.

- the menu is data, not code: `~/.config/omarchy/extensions/omarchy-menu.jsonc` merged with Omarchy's
  defaults under `/usr/share/omarchy/...`, plus desktop entries for the application entries;
- an entry names a command, not a window class, so the mapping has to be derived: the desktop entry's
  `StartupWMClass` when it exists, the basename of the command when it does not, and a measured fallback
  (launch once and read `hyprctl clients -j`'s `class` for the new window) for the rest;
- unknown mappings must stay visible in the list as "class not resolved yet", not be dropped: a user-added
  program is exactly the case that will not resolve from a desktop file;
- tests: the parser reads the merged list (defaults plus user file), keeps user-added entries, resolves the
  classes it can, and prints what it could not resolve.

## Known limits of the current implementation

- the token covers one window. A second window of the same app opens wherever the user is when it maps;
- an app that starts slower than `misc:initial_workspace_token_timeout` (10 s by default) loses the token
  before its first window maps, and that window opens wherever the user is by then;
- an app that maps a throwaway window first (a splash) uses the token up on the splash; its real window
  then opens wherever the user is;
- a launch made by a process Hyprland did not exec has no token to carry. The Omarchy app menu runs its
  commands in the shell, and the shell is started as an exec-once (which gets no token), so menu launches
  keep the old behaviour until one of the options above gives that path a workspace explicitly.

Profile windows are not affected by any of these: their `workspace` window rule places them.
