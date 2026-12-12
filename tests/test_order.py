"""Hermetic checks of how built-in-layout (dwindle) workspaces are compared with their profile tree.

Run: python3 -m unittest tests/test_order.py
"""

import contextlib
import importlib.util
import io
import itertools
import json
import os
import re
import unittest
from importlib.machinery import SourceFileLoader

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_loader = SourceFileLoader("omarchy_layout_cli", os.path.join(ROOT, "bin", "layout"))
_spec = importlib.util.spec_from_loader("omarchy_layout_cli", _loader)
cli = importlib.util.module_from_spec(_spec)
_loader.exec_module(cli)

# The work area of the 3200x900 logical monitor with a 30 px bar, as dwindle sees it.
AREA = (12, 42, 3176, 846)

# Two chats sharing the left half, an editor alone in the right half.
CHAT_WALL = {
    "layout": "dwindle",
    "split": "columns",
    "ratios": [0.5, 0.5],
    "children": [
        {
            "split": "columns",
            "ratios": [0.5, 0.5],
            "children": [{"class": "ChatA"}, {"class": "ChatB"}],
        },
        {"class": "Editor"},
    ],
}

# Measured on the live session, 2026-10-07 17:01, after the old order check said "ok":
# ChatA spans the left half and the other two share the right one.
WRONG_TREE = [
    ("ChatA", (12, 42, 1581, 846)),
    ("ChatB", (1607, 42, 781, 846)),
    ("Editor", (2402, 42, 786, 846)),
]
# The same session when the tree was right.
RIGHT_TREE = [
    ("ChatA", (12, 42, 781, 846)),
    ("ChatB", (807, 42, 786, 846)),
    ("Editor", (1607, 42, 1581, 846)),
]

# Center preset: left, middle, right columns.
CENTER_WALL = {
    "layout": "center",
    "split": "columns",
    "children": [{"class": "Left"}, {"class": "Middle"}, {"class": "Right"}],
}
CENTER_RIGHT_TREE = [
    ("Left", (12, 42, 785, 846)),
    ("Middle", (809, 42, 1582, 846)),
    ("Right", (2403, 42, 785, 846)),
]


def relabel(rects, order):
    return [(klass, rect) for klass, (_, rect) in zip(order, rects)]


class Classify(unittest.TestCase):
    def test_a_window_spanning_the_wrong_half_needs_a_rebuild(self):
        # Reads ChatA | ChatB | Editor left to right, which is what the old check compared.
        self.assertEqual(cli.classify(WRONG_TREE, CHAT_WALL, AREA), "rebuild")

    def test_the_profile_tree_is_ok(self):
        self.assertEqual(cli.classify(RIGHT_TREE, CHAT_WALL, AREA), "ok")

    def test_right_cells_with_the_wrong_windows_need_a_swap(self):
        swapped = relabel(RIGHT_TREE, ["ChatA", "Editor", "ChatB"])
        self.assertEqual(cli.classify(swapped, CHAT_WALL, AREA), "swap")

    def test_a_missing_window_waits(self):
        self.assertEqual(cli.classify(RIGHT_TREE[:2], CHAT_WALL, AREA), "incomplete")

    def test_a_window_outside_the_profile_is_left_alone(self):
        extra = RIGHT_TREE + [("Other", (1607, 500, 1581, 388))]
        self.assertEqual(cli.classify(extra, CHAT_WALL, AREA), "foreign")


    def test_center_preset_in_right_cells_is_ok(self):
        self.assertEqual(cli.classify(CENTER_RIGHT_TREE, CENTER_WALL, AREA), "ok")

    def test_center_preset_with_swapped_windows_needs_swap(self):
        swapped = relabel(CENTER_RIGHT_TREE, ["Middle", "Left", "Right"])
        self.assertEqual(cli.classify(swapped, CENTER_WALL, AREA), "swap")

    def test_center_preset_with_wrong_cell_shapes_needs_rebuild(self):
        wrong_shapes = relabel(WRONG_TREE, ["Left", "Middle", "Right"])
        self.assertEqual(cli.classify(wrong_shapes, CENTER_WALL, AREA), "rebuild")

    def test_center_preset_missing_window_is_incomplete(self):
        self.assertEqual(cli.classify(CENTER_RIGHT_TREE[:2], CENTER_WALL, AREA), "incomplete")

    def test_center_preset_extra_window_is_foreign(self):
        extra = CENTER_RIGHT_TREE + [("Other", (500, 42, 200, 846))]
        self.assertEqual(cli.classify(extra, CENTER_WALL, AREA), "foreign")

class BuildPlan(unittest.TestCase):
    def test_the_second_half_is_split_off_before_the_first_half_grows(self):
        start, steps = cli.build_steps(CHAT_WALL)
        self.assertEqual(start, "ChatA")
        self.assertEqual(steps, [("Editor", "ChatA", "columns"), ("ChatB", "ChatA", "columns")])

    def test_simulated_inserts_reproduce_the_profile_cells(self):
        start, steps = cli.build_steps(CHAT_WALL)
        cells = {start: (0.0, 0.0, 1.0, 1.0)}
        for new, target, split in steps:
            x, y, w, h = cells[target]
            if split == "columns":
                cells[target], cells[new] = (x, y, w / 2, h), (x + w / 2, y, w / 2, h)
            else:
                cells[target], cells[new] = (x, y, w, h / 2), (x, y + h / 2, w, h / 2)
        self.assertEqual(cells["Editor"], (0.5, 0.0, 0.5, 1.0))
        self.assertEqual(cells["ChatA"], (0.0, 0.0, 0.25, 1.0))
        self.assertEqual(cells["ChatB"], (0.25, 0.0, 0.25, 1.0))

    def test_three_columns_nest_to_the_right(self):
        node = {"split": "columns", "children": [{"class": "A"}, {"class": "B"}, {"class": "C"}]}
        self.assertEqual(cli.build_steps(node), ("A", [("B", "A", "columns"), ("C", "B", "columns")]))

    def test_the_wall_is_buildable_on_a_wide_screen(self):
        self.assertTrue(cli.build_feasible(CHAT_WALL, AREA, 1.0))

    def test_rows_in_a_wide_cell_cannot_be_built(self):
        # dwindle splits a wide cell side by side, whatever the profile asks.
        node = {"split": "rows", "children": [{"class": "Top"}, {"class": "Bottom"}]}
        self.assertFalse(cli.build_feasible(node, AREA, 1.0))



class CenterPreset(unittest.TestCase):
    def test_expected_cells_default_ratio(self):
        boxes = cli.natural_boxes(CENTER_WALL, AREA)
        self.assertEqual(
            boxes,
            [
                ("Left", (12, 42, 785, 846)),
                ("Middle", (809, 42, 1582, 846)),
                ("Right", (2403, 42, 785, 846)),
            ],
        )

    def test_expected_cells_non_default_ratio(self):
        node = {
            "layout": "center",
            "split": "columns",
            "ratios": [0.2, 0.6, 0.2],
            "children": [{"class": "Left"}, {"class": "Middle"}, {"class": "Right"}],
        }
        boxes = cli.natural_boxes(node, AREA)
        self.assertEqual(
            boxes,
            [
                ("Left", (12, 42, 626, 846)),
                ("Middle", (650, 42, 1900, 846)),
                ("Right", (2562, 42, 626, 846)),
            ],
        )

    def test_child_count_less_than_three_rejected(self):
        node = {
            "layout": "center",
            "split": "columns",
            "children": [{"class": "Left"}, {"class": "Right"}],
        }
        with self.assertRaises(ValueError) as ctx:
            cli.validate_workspace_node("3", node)
        self.assertIn("exactly 3 children", str(ctx.exception))

    def test_child_count_more_than_three_rejected(self):
        node = {
            "layout": "center",
            "split": "columns",
            "children": [
                {"class": "A"},
                {"class": "B"},
                {"class": "C"},
                {"class": "D"},
            ],
        }
        with self.assertRaises(ValueError) as ctx:
            cli.validate_workspace_node("3", node)
        self.assertIn("exactly 3 children", str(ctx.exception))

    def test_non_leaf_child_rejected(self):
        node = {
            "layout": "center",
            "split": "columns",
            "children": [
                {"class": "A"},
                {"split": "columns", "children": [{"class": "B"}]},
                {"class": "C"},
            ],
        }
        with self.assertRaises(ValueError) as ctx:
            cli.validate_workspace_node("3", node)
        self.assertIn("must be a leaf", str(ctx.exception))

    def test_unequal_side_ratios_rejected(self):
        node = {
            "layout": "center",
            "split": "columns",
            "ratios": [0.2, 0.5, 0.3],
            "children": [{"class": "A"}, {"class": "B"}, {"class": "C"}],
        }
        with self.assertRaises(ValueError) as ctx:
            cli.validate_workspace_node("3", node)
        self.assertIn("equal sides", str(ctx.exception))

    def test_non_columns_split_rejected(self):
        node = {
            "layout": "center",
            "split": "rows",
            "children": [{"class": "A"}, {"class": "B"}, {"class": "C"}],
        }
        with self.assertRaises(ValueError) as ctx:
            cli.validate_workspace_node("3", node)
        self.assertIn("split 'columns'", str(ctx.exception))

    def test_parking_behavior(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            saved = (cli.STATE_DIR, cli.INSTANCE)
            cli.STATE_DIR, cli.INSTANCE = tmp, "session-test"
            try:
                self.assertTrue(cli.parking("3", CENTER_WALL, "external"))
                open(cli.assembled_flag("3"), "w").close()
                self.assertFalse(cli.parking("3", CENTER_WALL, "external"))
            finally:
                cli.STATE_DIR, cli.INSTANCE = saved

class Parking(unittest.TestCase):
    def setUp(self):
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (cli.STATE_DIR, cli.INSTANCE)
        cli.STATE_DIR, cli.INSTANCE = self.tmp.name, "session-a"

    def tearDown(self):
        cli.STATE_DIR, cli.INSTANCE = self.saved
        self.tmp.cleanup()

    def test_a_dwindle_workspace_is_parked_until_this_session_assembled_it(self):
        self.assertTrue(cli.parking("2", CHAT_WALL, "external"))
        open(cli.assembled_flag("2"), "w").close()
        self.assertFalse(cli.parking("2", CHAT_WALL, "external"))

    def test_a_flag_from_another_session_does_not_count(self):
        open(os.path.join(cli.STATE_DIR, "assembled-session-b-2"), "w").close()
        self.assertTrue(cli.parking("2", CHAT_WALL, "external"))

    def test_the_laptop_panel_and_managed_workspaces_never_park(self):
        self.assertFalse(cli.parking("2", CHAT_WALL, "internal"))
        managed = {key: value for key, value in CHAT_WALL.items() if key != "layout"}
        self.assertFalse(cli.parking("2", managed, "external"))

    def test_nothing_parks_once_this_sessions_first_apply_has_ended(self):
        open(cli.applied_flag(), "w").close()
        self.assertFalse(cli.parking("2", CHAT_WALL, "external"))

    def test_apply_drops_the_applied_flag_of_another_session_only(self):
        other = os.path.join(cli.STATE_DIR, "applied-session-b")
        for path in (other, cli.applied_flag()):
            open(path, "w").close()
        cli.prune_other_session_state()
        self.assertFalse(os.path.exists(other))
        self.assertTrue(os.path.exists(cli.applied_flag()))


class PlanSwaps(unittest.TestCase):
    def test_every_permutation_is_sorted_in_at_most_n_minus_one_swaps(self):
        desired = ["A", "B", "C", "D"]
        for current in itertools.permutations(desired):
            order = list(current)
            swaps = cli.plan_swaps(order, desired)
            for i, j in swaps:
                order[i], order[j] = order[j], order[i]
            self.assertEqual(order, desired, current)
            self.assertLessEqual(len(swaps), len(desired) - 1, current)

    def test_every_permutation_of_three_is_sorted_in_at_most_two_swaps(self):
        desired = ["Left", "Middle", "Right"]
        for current in itertools.permutations(desired):
            order = list(current)
            swaps = cli.plan_swaps(order, desired)
            for i, j in swaps:
                order[i], order[j] = order[j], order[i]
            self.assertEqual(order, desired, current)
            self.assertLessEqual(len(swaps), 2, current)


class WorkspaceLayoutPersistence(unittest.TestCase):
    def setUp(self):
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.saved_dir = cli.WORKSPACE_LAYOUTS_DIR
        self.saved_profile_path = cli.PROFILE_PATH
        self.saved_env_profile = os.environ.get("OMARCHY_LAYOUT_PROFILE")
        self.saved_env_layouts = os.environ.get("OMARCHY_LAYOUT_WORKSPACE_LAYOUTS_DIR")

        cli.WORKSPACE_LAYOUTS_DIR = self.tmp.name
        if "OMARCHY_LAYOUT_WORKSPACE_LAYOUTS_DIR" in os.environ:
            del os.environ["OMARCHY_LAYOUT_WORKSPACE_LAYOUTS_DIR"]

    def tearDown(self):
        cli.WORKSPACE_LAYOUTS_DIR = self.saved_dir
        cli.PROFILE_PATH = self.saved_profile_path
        if self.saved_env_profile is not None:
            os.environ["OMARCHY_LAYOUT_PROFILE"] = self.saved_env_profile
        elif "OMARCHY_LAYOUT_PROFILE" in os.environ:
            del os.environ["OMARCHY_LAYOUT_PROFILE"]

        if self.saved_env_layouts is not None:
            os.environ["OMARCHY_LAYOUT_WORKSPACE_LAYOUTS_DIR"] = self.saved_env_layouts
        elif "OMARCHY_LAYOUT_WORKSPACE_LAYOUTS_DIR" in os.environ:
            del os.environ["OMARCHY_LAYOUT_WORKSPACE_LAYOUTS_DIR"]

        self.tmp.cleanup()

    def test_override_profile_never_persists_layout_files(self):
        profile = {"workspaces": {"1": {"class": "A"}}}
        cli.PROFILE_PATH = "/tmp/fake-profile.json"
        os.environ["OMARCHY_LAYOUT_PROFILE"] = "/tmp/fake-profile.json"

        written = cli.write_workspace_layouts(profile, "external", dry_run=False)
        self.assertEqual(written, [])
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_default_profile_persists_files_and_cleans_stale_files(self):
        cli.PROFILE_PATH = None
        if "OMARCHY_LAYOUT_PROFILE" in os.environ:
            del os.environ["OMARCHY_LAYOUT_PROFILE"]

        stale_path = os.path.join(self.tmp.name, "6.lua")
        with open(stale_path, "w") as f:
            f.write("-- written by omarchy-layout - https://github.com/ivanvan08/omarchy-layout\n")
            f.write('hl.workspace_rule({ workspace = "6", layout = "lua:omarchy-layout" })\n')

        foreign_path = os.path.join(self.tmp.name, "8.lua")
        with open(foreign_path, "w") as f:
            f.write('-- written by omarchy toggle\nhl.workspace_rule({ workspace = "8", layout = "dwindle" })\n')

        profile = {"workspaces": {"1": {"class": "A"}}}

        dry_written = cli.write_workspace_layouts(profile, "external", dry_run=True)
        self.assertEqual(dry_written, [os.path.join(self.tmp.name, "1.lua")])
        self.assertTrue(os.path.exists(stale_path))
        self.assertTrue(os.path.exists(foreign_path))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "1.lua")))

        written = cli.write_workspace_layouts(profile, "external", dry_run=False)
        self.assertEqual(written, [os.path.join(self.tmp.name, "1.lua")])
        self.assertFalse(os.path.exists(stale_path))
        self.assertTrue(os.path.exists(foreign_path))
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "1.lua")))

    def test_a_leftover_mode_file_is_pruned_and_a_preset_is_kept(self):
        cli.PROFILE_PATH = None
        if "OMARCHY_LAYOUT_PROFILE" in os.environ:
            del os.environ["OMARCHY_LAYOUT_PROFILE"]

        # What the version that persisted the mode wrote: the mode rule, no header. For a workspace the
        # profile names (2) and one it does not (special-scratchpad).
        for name, selector in (("2.lua", "2"), ("special-scratchpad.lua", "special:scratchpad")):
            with open(os.path.join(self.tmp.name, name), "w") as f:
                f.write(cli.mode_rule_text(selector) + "\n")
        # A profile centre preset: our header plus the same rule - a legitimate persistent layout.
        preset = os.path.join(self.tmp.name, "3.lua")
        with open(preset, "w") as f:
            f.write("-- written by omarchy-layout - https://github.com/ivanvan08/omarchy-layout\n")
            f.write(cli.mode_rule_text("3") + "\n")

        profile = {"workspaces": {"3": {"layout": "center", "split": "columns", "children": []}}}
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            cli.write_workspace_layouts(profile, "external", dry_run=True)
        self.assertIn("2.lua", printed.getvalue())
        self.assertIn("special-scratchpad.lua", printed.getvalue())
        self.assertNotIn("3.lua", printed.getvalue())
        self.assertEqual(sorted(os.listdir(self.tmp.name)),
                         ["2.lua", "3.lua", "special-scratchpad.lua"], "dry-run deletes nothing")

        cli.write_workspace_layouts(profile, "external", dry_run=False)
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["3.lua"], "the preset must survive")
        with open(preset) as handle:
            self.assertIn(cli.mode_rule_text("3"), handle.read())



class CenterCommandSelection(unittest.TestCase):
    def setUp(self):
        self.monitors = [
            {
                "id": 0,
                "name": "Virtual-1",
                "x": 0,
                "y": 0,
                "width": 3200,
                "height": 900,
                "scale": 1.0,
                "activeWorkspace": {"id": 2, "name": "2"},
                "specialWorkspace": {"id": 0, "name": ""},
            }
        ]
        self.tiled_left = {
            "address": "0x101",
            "class": "Left",
            "at": [12, 42],
            "size": [786, 846],
            "workspace": {"id": 2, "name": "2"},
            "floating": False,
            "mapped": True,
        }
        self.tiled_center = {
            "address": "0x102",
            "class": "Center",
            "at": [812, 42],
            "size": [1576, 846],
            "workspace": {"id": 2, "name": "2"},
            "floating": False,
            "mapped": True,
        }
        self.tiled_right = {
            "address": "0x103",
            "class": "Right",
            "at": [2402, 42],
            "size": [786, 846],
            "workspace": {"id": 2, "name": "2"},
            "floating": False,
            "mapped": True,
        }
        self.clients = [self.tiled_left, self.tiled_center, self.tiled_right]

    def test_hover_inside_tiled_window(self):
        cursor = (2500, 200)  # inside tiled_right
        target, err = cli.find_target_window(cursor, self.clients, self.monitors, None)
        self.assertIsNone(err)
        self.assertEqual(target, self.tiled_right)

    def test_hover_in_gap_falls_back_to_active(self):
        cursor = (805, 200)  # in gap between 798 and 812
        active = self.tiled_left
        target, err = cli.find_target_window(cursor, self.clients, self.monitors, active)
        self.assertIsNone(err)
        self.assertEqual(target, self.tiled_left)

    def test_hover_in_gap_with_no_active_window(self):
        cursor = (805, 200)  # in gap
        target, err = cli.find_target_window(cursor, self.clients, self.monitors, None)
        self.assertEqual(err, "none")
        self.assertIsNone(target)

    def test_floating_window_on_top_returns_floating_error(self):
        floating = {
            "address": "0x201",
            "class": "Float",
            "at": [900, 100],
            "size": [400, 300],
            "workspace": {"id": 2, "name": "2"},
            "floating": True,
            "mapped": True,
        }
        clients = [self.tiled_left, self.tiled_center, self.tiled_right, floating]
        cursor = (1000, 200)  # inside floating window (and inside tiled_center)
        target, err = cli.find_target_window(cursor, clients, self.monitors, None)
        self.assertEqual(err, "floating")
        self.assertIsNone(target)

    def test_shown_special_workspace_takes_precedence(self):
        special_monitors = [
            {
                "id": 0,
                "name": "Virtual-1",
                "x": 0,
                "y": 0,
                "width": 3200,
                "height": 900,
                "scale": 1.0,
                "activeWorkspace": {"id": 2, "name": "2"},
                "specialWorkspace": {"id": -99, "name": "special:scratchpad"},
            }
        ]
        special_window = {
            "address": "0x301",
            "class": "Special",
            "at": [812, 42],
            "size": [1576, 846],
            "workspace": {"id": -99, "name": "special:scratchpad"},
            "floating": False,
            "mapped": True,
        }
        clients = self.clients + [special_window]
        cursor = (1000, 200)  # inside both special_window and tiled_center
        target, err = cli.find_target_window(cursor, clients, special_monitors, None)
        self.assertIsNone(err)
        self.assertEqual(target, special_window)

    def test_identify_master_window(self):
        workarea_mid_x = 1600.0
        # 1 window
        self.assertEqual(cli.identify_master_window([self.tiled_center], workarea_mid_x), self.tiled_center)

        # 2 windows (center and left)
        two_wins = [self.tiled_left, self.tiled_center]
        self.assertEqual(cli.identify_master_window(two_wins, workarea_mid_x), self.tiled_center)

        # 3 windows (left, center, right)
        self.assertEqual(cli.identify_master_window(self.clients, workarea_mid_x), self.tiled_center)

        # 4 windows (stacked sides)
        w4_top_left = {
            "address": "0x401", "class": "TL", "at": [12, 42], "size": [786, 416],
            "workspace": {"id": 2, "name": "2"}, "floating": False, "mapped": True,
        }
        w4_bot_left = {
            "address": "0x402", "class": "BL", "at": [12, 472], "size": [786, 416],
            "workspace": {"id": 2, "name": "2"}, "floating": False, "mapped": True,
        }
        four_wins = [w4_top_left, w4_bot_left, self.tiled_center, self.tiled_right]
        self.assertEqual(cli.identify_master_window(four_wins, workarea_mid_x), self.tiled_center)

        # 5 windows
        w5_bot_right = {
            "address": "0x501", "class": "BR", "at": [2402, 472], "size": [786, 416],
            "workspace": {"id": 2, "name": "2"}, "floating": False, "mapped": True,
        }
        five_wins = [w4_top_left, w4_bot_left, self.tiled_center, self.tiled_right, w5_bot_right]
        self.assertEqual(cli.identify_master_window(five_wins, workarea_mid_x), self.tiled_center)

    def test_swap_plan(self):
        # Target already master -> no swap
        self.assertEqual(cli.plan_center_swap(self.tiled_center, self.tiled_center), [])

        # Target is side window -> swap with master
        swaps = cli.plan_center_swap(self.tiled_right, self.tiled_center)
        self.assertEqual(swaps, [("0x103", "0x102")])

    def test_workarea_mid_x_accounts_for_scale_and_reserved_area(self):
        monitor = {"x": 0, "width": 5120, "scale": 2, "reserved": [12, 30, 12, 0]}
        # logical width 2560, work area 12..2548, middle 1280
        self.assertEqual(cli.workarea_mid_x(monitor), 1280.0)
        self.assertEqual(cli.workarea_mid_x({"x": 3200, "width": 1920, "scale": 1}), 4160.0)
        self.assertEqual(cli.workarea_mid_x(None), 0.0)

    def test_is_centered_uses_the_shape_tolerance(self):
        mid = 1600.0
        self.assertTrue(cli.is_centered(self.tiled_center, mid))  # 812 + 1576/2 = 1600
        offset = dict(self.tiled_center, at=[840, 42])
        self.assertTrue(cli.is_centered(offset, mid))  # 28 px off, inside the 32 px tolerance
        off = dict(self.tiled_center, at=[900, 42])
        self.assertFalse(cli.is_centered(off, mid))  # 88 px off


SPECIAL = "special:scratchpad"


def scratchpad_window(address, klass, at, size):
    return {
        "address": address,
        "class": klass,
        "at": at,
        "size": size,
        "workspace": {"id": -98, "name": SPECIAL},
        "floating": False,
        "mapped": True,
        "monitor": 0,
    }


# Dwindle-ish geometry on the 3200x900 work area: A and B share the left half, C is the wide right
# column, so the tree is [[A | B] | C].
SPECIAL_BEFORE = [
    scratchpad_window("0xa01", "A", [12, 42], [785, 846]),
    scratchpad_window("0xa02", "B", [809, 42], [785, 846]),
    scratchpad_window("0xa03", "C", [1606, 42], [1582, 846]),
]
# After the switch: B is the centred master (middle 967 + 1266/2 = 1600 = the work-area middle).
SPECIAL_AFTER = [
    scratchpad_window("0xa01", "A", [12, 42], [943, 846]),
    scratchpad_window("0xa02", "B", [967, 42], [1266, 846]),
    scratchpad_window("0xa03", "C", [2245, 42], [943, 846]),
]
SPECIAL_MONITOR = {
    "id": 0,
    "name": "Virtual-1",
    "x": 0,
    "y": 0,
    "width": 3200,
    "height": 900,
    "scale": 1,
    "reserved": [0, 30, 0, 0],
    "activeWorkspace": {"id": 1, "name": "1"},
    "specialWorkspace": {"id": -98, "name": SPECIAL},
}
SPECIAL_CURSOR = (2700, 400)  # inside C in both frames (BEFORE 1606..3188, AFTER 2245..3188)


class CenterToggle(unittest.TestCase):
    """The real cmd_center as a toggle, against a faked compositor, on a scratchpad (negative id)."""

    def setUp(self):
        import argparse
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.state_dir = os.path.join(self.tmp.name, "state")
        self.layouts_dir = os.path.join(self.tmp.name, "workspace-layouts")
        os.makedirs(self.state_dir)
        os.makedirs(self.layouts_dir)

        self.saved = (
            cli.STATE_DIR,
            cli.WORKSPACE_LAYOUTS_DIR,
            cli.INSTANCE,
            cli.cursor_position,
            cli.clients,
            cli.hyprctl_json,
            cli.eval_lua,
            cli.send_notification,
            cli.rebuild_workspace,
        )
        self.saved_env = os.environ.pop("OMARCHY_LAYOUT_WORKSPACE_LAYOUTS_DIR", None)
        cli.STATE_DIR = self.state_dir
        cli.WORKSPACE_LAYOUTS_DIR = self.layouts_dir
        cli.INSTANCE = "test-session"
        self.argparse = argparse

        self.evals = []
        self.rebuilds = []
        self.mastered = False
        self.layouts = [{"id": -98, "name": SPECIAL, "tiledLayout": "dwindle"}]

        def read_clients():
            frame = SPECIAL_AFTER if self.mastered else SPECIAL_BEFORE
            return [dict(c) for c in frame]

        cli.cursor_position = lambda: SPECIAL_CURSOR
        cli.clients = read_clients
        cli.hyprctl_json = self.fake_query
        cli.eval_lua = self.fake_eval
        cli.send_notification = lambda *a, **k: None
        cli.rebuild_workspace = lambda ws, node, live, area: (self.rebuilds.append((ws, node)), "rebuilt")[1]

    def fake_query(self, *args):
        if args == ("monitors",):
            return [SPECIAL_MONITOR]
        if args == ("activewindow",):
            return None
        return self.layouts

    def fake_eval(self, lua):
        """Record the call and model the compositor: a workspace_rule eval swaps the geometry."""
        self.evals.append(lua)
        match = re.search(r'workspace_rule\(\{ workspace = "[^"]+", layout = "([^"]+)"', lua)
        if match:
            self.mastered = match.group(1) == "master"
            self.layouts = [dict(w, tiledLayout=match.group(1)) for w in self.layouts]
        return True

    def tearDown(self):
        (
            cli.STATE_DIR,
            cli.WORKSPACE_LAYOUTS_DIR,
            cli.INSTANCE,
            cli.cursor_position,
            cli.clients,
            cli.hyprctl_json,
            cli.eval_lua,
            cli.send_notification,
            cli.rebuild_workspace,
        ) = self.saved
        if self.saved_env is not None:
            os.environ["OMARCHY_LAYOUT_WORKSPACE_LAYOUTS_DIR"] = self.saved_env
        self.tmp.cleanup()

    def run_center(self, mode=None):
        return cli.cmd_center(self.argparse.Namespace(mode=mode, verbose=False))

    def state_files(self):
        return sorted(name for name in os.listdir(self.state_dir) if name.startswith("center-"))

    def layout_files(self):
        return sorted(os.listdir(self.layouts_dir))

    def test_a_special_workspace_is_addressed_by_name_and_never_by_its_negative_id(self):
        self.run_center()
        rules = [lua for lua in self.evals if "workspace_rule" in lua]
        self.assertEqual(len(rules), 1, self.evals)
        self.assertIn(f'workspace = "{SPECIAL}"', rules[0])
        swaps = [lua for lua in self.evals if "window.swap" in lua]
        self.assertEqual(len(swaps), 1, self.evals)
        self.assertIn("0xa03", swaps[0])  # the hovered window C
        self.assertIn("0xa02", swaps[0])  # the master B
        for lua in self.evals:
            self.assertIsNone(re.search(r"-\d", lua), lua)

    def test_the_live_rule_has_no_negative_number_and_nothing_is_persisted(self):
        self.run_center()
        # The mode is session-only: nothing may land in the workspace-layouts directory, because every
        # config load reads it (that is how a theme switch revived the mode with no keypress).
        self.assertEqual(self.layout_files(), [], self.layout_files())
        rules = [lua for lua in self.evals if "workspace_rule" in lua]
        self.assertEqual(len(rules), 1, self.evals)
        self.assertIn(f'workspace = "{SPECIAL}"', rules[0])
        self.assertIn('layout = "master"', rules[0])
        self.assertIn('orientation = "center"', rules[0])
        for lua in self.evals:
            self.assertIsNone(re.search(r"-\d", lua), lua)

    def test_on_records_the_previous_state_and_off_puts_it_back(self):
        self.run_center()
        state_files = self.state_files()
        self.assertEqual(len(state_files), 1, state_files)
        self.assertTrue(state_files[0].startswith("center-test-session-"), state_files[0])
        with open(os.path.join(self.state_dir, state_files[0])) as handle:
            state = json.load(handle)
        self.assertEqual(state["layout"], "dwindle")
        self.assertEqual(state["selector"], SPECIAL)
        self.assertEqual(state["layout_opts"], None)
        self.assertEqual(state["order"], ["A", "B", "C"])
        self.assertEqual(state["node"]["children"][0]["class"], "A")
        self.assertEqual(self.layout_files(), [], self.layout_files())

        before = len(self.evals)
        self.run_center()
        rules = [lua for lua in self.evals[before:] if "workspace_rule" in lua]
        self.assertEqual(len(rules), 1, self.evals[before:])
        self.assertIn('layout = "dwindle"', rules[0])
        self.assertEqual(self.rebuilds, [(SPECIAL, state["dwindle_node"])])
        self.assertEqual(self.state_files(), [])
        self.assertEqual(self.layout_files(), [])

    def test_the_recorded_dwindle_tree_nests_the_way_dwindle_built_it(self):
        # A and B share the left half, C is the wide right column: [[A | B] | C]. The flat `save`
        # shape cannot express that (it simulates to the wide column first), so the dwindle tree is
        # recorded separately and is what OFF rebuilds from.
        self.run_center()
        with open(os.path.join(self.state_dir, self.state_files()[0])) as handle:
            state = json.load(handle)
        self.assertEqual(
            state["dwindle_node"],
            {
                "split": "columns",
                "children": [
                    {"split": "columns", "children": [{"class": "A"}, {"class": "B"}]},
                    {"class": "C"},
                ],
            },
        )
        start, steps = cli.build_steps(state["dwindle_node"])
        boxes = {start: (12, 42, 5096, 1386)}
        for new, target, split in steps:
            x, y, w, h = boxes[target]
            boxes[target], boxes[new] = (x, y, w / 2, h), (x + w / 2, y, w / 2, h)
        self.assertGreater(boxes["C"][2], boxes["A"][2], boxes)  # the wide column is C
        self.assertEqual(boxes["A"][2], boxes["B"][2], boxes)

    def test_on_is_idempotent(self):
        self.run_center("on")
        first = len(self.evals)
        self.run_center("on")
        self.assertEqual(self.evals[first:], [])
        self.assertEqual(len(self.state_files()), 1)

    def test_off_without_a_recorded_state_does_nothing(self):
        self.assertEqual(self.run_center("off"), 0)
        self.assertEqual(self.evals, [])
        self.assertEqual(self.state_files(), [])

    def test_a_press_after_a_reload_turns_the_mode_on_again(self):
        self.run_center()  # mode ON, snapshot written
        # A config reload (theme switch, omarchy refresh, hyprctl reload) drops the mode but leaves the
        # snapshot behind; the next press must read the live state and centre again.
        self.mastered = False
        self.layouts = [{"id": -98, "name": SPECIAL, "tiledLayout": "dwindle"}]
        before = len(self.evals)

        self.assertEqual(self.run_center(), 0)
        rules = [lua for lua in self.evals[before:] if "workspace_rule" in lua]
        self.assertEqual(len(rules), 1, self.evals[before:])
        self.assertIn('layout = "master"', rules[0])
        self.assertEqual(len(self.state_files()), 1)

    def test_a_press_on_a_centred_workspace_with_nothing_recorded_does_nothing(self):
        # A profile centre preset (or a workspace centred by something else) has no recorded state to
        # put back, so a press leaves it alone.
        self.mastered = True
        self.layouts = [{"id": -98, "name": SPECIAL, "tiledLayout": "master"}]
        self.assertEqual(self.run_center(), 0)
        self.assertEqual(self.evals, [])
        self.assertEqual(self.state_files(), [])

    def test_off_deletes_a_leftover_mode_file_and_keeps_a_real_one(self):
        # The version that persisted the mode left a headerless mode rule here; OFF must clear it so a
        # reload cannot bring the mode back.
        real = '-- written by omarchy-layout\nhl.workspace_rule({ workspace = "special:scratchpad", layout = "dwindle" })\n'
        path = os.path.join(self.layouts_dir, "special-scratchpad.lua")
        with open(path, "w") as handle:
            handle.write(real)
        self.run_center("on")
        with open(path) as handle:
            self.assertEqual(handle.read(), real, "ON must not touch the layouts directory")
        self.run_center("off")
        with open(path) as handle:
            self.assertEqual(handle.read(), real, "OFF must keep a rule it did not write")

        with open(path, "w") as handle:
            handle.write(cli.mode_rule_text(SPECIAL) + "\n")
        self.assertEqual(self.run_center("off"), 0)
        self.assertEqual(self.layout_files(), [], "OFF must drop a leftover mode file")
        self.assertEqual(self.state_files(), [])

    def test_drop_mode_file_only_touches_the_mode_rule(self):
        mode = os.path.join(self.layouts_dir, "special-scratchpad.lua")
        foreign = os.path.join(self.layouts_dir, "special-other.lua")
        ours = os.path.join(self.layouts_dir, "3.lua")
        with open(mode, "w") as handle:
            handle.write(cli.mode_rule_text(SPECIAL) + "\n")
        with open(foreign, "w") as handle:
            handle.write('hl.workspace_rule({ workspace = "special:other", layout = "dwindle" })\n')
        with open(ours, "w") as handle:
            handle.write(f"-- written by omarchy-layout\n{cli.mode_rule_text('3')}\n")

        self.assertIsNone(cli.drop_mode_file(SPECIAL, "special-other"), "the wrong selector must not match")
        self.assertEqual(cli.mode_file_selector(cli.mode_rule_text("3") + "\n"), "3")
        self.assertIsNone(cli.mode_file_selector(f"-- written by omarchy-layout\n{cli.mode_rule_text('3')}\n"))
        self.assertEqual(sorted(cli.os.listdir(self.layouts_dir)),
                         ["3.lua", "special-other.lua", "special-scratchpad.lua"])

        self.assertEqual(cli.drop_mode_file(SPECIAL, "special-scratchpad"), mode)
        self.assertEqual(cli.drop_mode_file(None), None, "the remaining files are not mode files")
        self.assertEqual(sorted(cli.os.listdir(self.layouts_dir)), ["3.lua", "special-other.lua"])

    def test_prune_tree_drops_the_leaves_whose_window_is_gone(self):
        tree = {
            "split": "columns",
            "children": [
                {"split": "columns", "children": [{"class": "A"}, {"class": "GONE"}]},
                {"class": "C"},
            ],
        }
        self.assertEqual(
            cli.prune_tree_to_classes(tree, {"A", "C"}),
            {"split": "columns", "children": [{"class": "A"}, {"class": "C"}]},
        )
        self.assertEqual(
            cli.prune_tree_to_classes(tree, {"A"}),
            {"class": "A"},  # a node left with one child is just that child's box
        )
        self.assertIsNone(cli.prune_tree_to_classes(tree, set()))
        self.assertIsNone(cli.prune_tree_to_classes(None, {"A"}))
        with_ratios = {
            "split": "rows",
            "ratios": [0.2, 0.5, 0.3],
            "children": [{"class": "A"}, {"class": "GONE"}, {"class": "C"}],
        }
        self.assertEqual(
            cli.prune_tree_to_classes(with_ratios, {"A", "C"}),
            {"split": "rows", "ratios": [0.4, 0.6], "children": [{"class": "A"}, {"class": "C"}]},
        )

    def log_text(self) -> str:
        try:
            with open(os.path.join(self.state_dir, "log")) as handle:
                return handle.read()
        except OSError:
            return ""

    def test_off_with_a_window_that_closed_is_partial_not_failed(self):
        # The recorded tree names A, B and C; B closes while the mode is on.
        self.run_center()
        log_before = len(self.log_text())
        cli.clients = lambda: [dict(c) for c in SPECIAL_AFTER if c["class"] != "B"]
        self.rebuilds.clear()

        before = len(self.evals)
        self.assertEqual(self.run_center("off"), 0)
        rules = [lua for lua in self.evals[before:] if "workspace_rule" in lua]
        self.assertEqual(len(rules), 1, self.evals[before:])
        self.assertIn('layout = "dwindle"', rules[0], "the layout must be restored regardless")
        self.assertEqual(len(self.rebuilds), 1, self.rebuilds)
        self.assertNotIn("B", json.dumps(self.rebuilds[0][1]))
        line = self.log_text()[log_before:].strip()
        self.assertIn("restored-partial", line, line)
        self.assertIn("missing B", line, line)
        self.assertNotIn("failed", line, line)
        self.assertEqual(self.state_files(), [])
        self.assertEqual(self.layout_files(), [], "the leftover mode file is dropped either way")

    def test_stale_state_of_other_sessions_is_pruned(self):
        other = os.path.join(self.state_dir, "center-other-session-special-scratchpad.json")
        mine = os.path.join(self.state_dir, "center-test-session-3.json")
        flag = os.path.join(self.state_dir, "assembled-other-session-2")
        for path in (other, mine, flag):
            with open(path, "w") as handle:
                handle.write("{}\n")
        cli.prune_other_session_state()
        self.assertEqual(self.state_files(), ["center-test-session-3.json"])

    def test_rule_target_derivation(self):
        self.assertEqual(cli.workspace_rule_target({"id": 3, "name": "3"}), ("3", "3"))
        self.assertEqual(
            cli.workspace_rule_target({"id": -98, "name": SPECIAL}), (SPECIAL, "special-scratchpad")
        )
        self.assertEqual(cli.workspace_rule_target({"id": 7, "name": "web"}), ("7", "7"))
        self.assertIsNone(cli.workspace_rule_target({"id": -98, "name": ""}))


class CenterOnNormalWorkspace(unittest.TestCase):
    """The toggle on a numbered workspace whose rule file already exists (a profile workspace)."""

    def setUp(self):
        import argparse
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.state_dir = os.path.join(self.tmp.name, "state")
        self.layouts_dir = os.path.join(self.tmp.name, "workspace-layouts")
        os.makedirs(self.state_dir)
        os.makedirs(self.layouts_dir)
        self.original = '-- written by omarchy-layout - https://github.com/ivanvan08/omarchy-layout\nhl.workspace_rule({ workspace = "2", layout = "dwindle" })\n'
        self.rule_path = os.path.join(self.layouts_dir, "2.lua")
        with open(self.rule_path, "w") as handle:
            handle.write(self.original)

        self.saved = (
            cli.STATE_DIR, cli.WORKSPACE_LAYOUTS_DIR, cli.INSTANCE,
            cli.cursor_position, cli.clients, cli.hyprctl_json, cli.eval_lua, cli.rebuild_workspace,
        )
        cli.STATE_DIR, cli.WORKSPACE_LAYOUTS_DIR, cli.INSTANCE = self.state_dir, self.layouts_dir, "test-session"
        self.argparse = argparse
        self.evals = []

        windows = [
            {"address": "0xb01", "class": "A", "at": [12, 42], "size": [785, 846],
             "workspace": {"id": 2, "name": "2"}, "floating": False, "mapped": True, "monitor": 0},
            {"address": "0xb02", "class": "B", "at": [809, 42], "size": [785, 846],
             "workspace": {"id": 2, "name": "2"}, "floating": False, "mapped": True, "monitor": 0},
            {"address": "0xb03", "class": "C", "at": [1606, 42], "size": [1582, 846],
             "workspace": {"id": 2, "name": "2"}, "floating": False, "mapped": True, "monitor": 0},
        ]
        after = [dict(w, at=[12, 42], size=[943, 846]) for w in windows[:1]]
        after.append(dict(windows[1], at=[967, 42], size=[1266, 846]))
        after.append(dict(windows[2], at=[2245, 42], size=[943, 846]))
        self.mastered = False

        def read_clients():
            return [dict(c) for c in (after if self.mastered else windows)]

        monitor = dict(SPECIAL_MONITOR, activeWorkspace={"id": 2, "name": "2"}, specialWorkspace={"id": 0, "name": ""})
        self.layouts = [{"id": 2, "name": "2", "tiledLayout": "dwindle"}]
        cli.cursor_position = lambda: SPECIAL_CURSOR
        cli.clients = read_clients
        cli.hyprctl_json = lambda *args: [monitor] if args == ("monitors",) else (None if args == ("activewindow",) else self.layouts)
        cli.eval_lua = self.fake_eval
        cli.rebuild_workspace = lambda ws, node, live, area: "rebuilt"

    def fake_eval(self, lua):
        """Record the call and model the compositor: a workspace_rule eval swaps the geometry."""
        self.evals.append(lua)
        match = re.search(r'workspace_rule\(\{ workspace = "[^"]+", layout = "([^"]+)"', lua)
        if match:
            self.mastered = match.group(1) == "master"
            self.layouts = [dict(w, tiledLayout=match.group(1)) for w in self.layouts]
        return True

    def tearDown(self):
        (
            cli.STATE_DIR, cli.WORKSPACE_LAYOUTS_DIR, cli.INSTANCE,
            cli.cursor_position, cli.clients, cli.hyprctl_json, cli.eval_lua, cli.rebuild_workspace,
        ) = self.saved
        self.tmp.cleanup()

    def test_a_numbered_workspace_keeps_its_numeric_key_and_leaves_the_rule_file_alone(self):
        cli.cmd_center(self.argparse.Namespace(mode=None, verbose=False))
        self.assertEqual(sorted(os.listdir(self.layouts_dir)), ["2.lua"])
        with open(self.rule_path) as handle:
            self.assertEqual(handle.read(), self.original, "ON must not touch the layouts directory")
        self.assertEqual(sorted(n for n in os.listdir(self.state_dir) if n.startswith("center-")),
                         ["center-test-session-2.json"])
        rules = [lua for lua in self.evals if "workspace_rule" in lua]
        self.assertEqual(rules[-1], 'hl.workspace_rule({ workspace = "2", layout = "master", layout_opts = { orientation = "center" } }); ')

        cli.cmd_center(self.argparse.Namespace(mode="off", verbose=False))
        with open(self.rule_path) as handle:
            self.assertEqual(handle.read(), self.original)
        self.assertEqual([n for n in os.listdir(self.state_dir) if n.startswith("center-")], [])
        rules = [lua for lua in self.evals if "workspace_rule" in lua]
        self.assertEqual(rules[-1], 'hl.workspace_rule({ workspace = "2", layout = "dwindle" })')

    def test_a_leftover_mode_file_for_a_numbered_workspace_is_dropped_on_a_press(self):
        with open(self.rule_path, "w") as handle:
            handle.write(cli.mode_rule_text("2") + "\n")
        cli.cmd_center(self.argparse.Namespace(mode="off", verbose=False))
        self.assertEqual(os.listdir(self.layouts_dir), [], "a stale mode file must not survive a press")


class LiveMode(unittest.TestCase):
    """Only outputs that show workspaces of their own decide between tiling and scrolling."""

    def setUp(self):
        self.saved_env = os.environ.get("OMARCHY_LAYOUT_FAKE_MONITORS")
        self.saved_json = cli.hyprctl_json

    def tearDown(self):
        cli.hyprctl_json = self.saved_json
        if self.saved_env is None:
            os.environ.pop("OMARCHY_LAYOUT_FAKE_MONITORS", None)
        else:
            os.environ["OMARCHY_LAYOUT_FAKE_MONITORS"] = self.saved_env

    def mode_for(self, monitors):
        os.environ["OMARCHY_LAYOUT_FAKE_MONITORS"] = monitors
        return cli.live_mode(), cli.mode()

    def test_fallback_is_not_an_external_monitor(self):
        self.assertEqual(self.mode_for("eDP-1,FALLBACK"), ("internal", "internal"))

    def test_a_headless_output_is_not_an_external_monitor(self):
        self.assertEqual(self.mode_for("eDP-1,HEADLESS-2"), ("internal", "internal"))

    def test_a_dock_is_external(self):
        self.assertEqual(self.mode_for("eDP-1,DP-3"), ("external", "external"))
        self.assertEqual(self.mode_for("DP-3"), ("external", "external"))

    def test_with_only_fallback_the_monitors_cannot_tell(self):
        self.assertEqual(self.mode_for("FALLBACK"), (None, "internal"))

    def test_mirrors_and_disabled_monitors_from_hyprctl_do_not_count(self):
        os.environ.pop("OMARCHY_LAYOUT_FAKE_MONITORS", None)
        cli.hyprctl_json = lambda *args: [
            {"name": "eDP-1", "disabled": False, "mirrorOf": "none"},
            {"name": "DP-3", "disabled": False, "mirrorOf": "0"},
            {"name": "HDMI-A-1", "disabled": True, "mirrorOf": "none"},
            {"name": "FALLBACK", "disabled": False, "mirrorOf": "none"},
        ]
        self.assertEqual(cli.live_mode(), "internal")


class ModeSync(unittest.TestCase):
    """`mode-sync` brings the compiled profile, the live rules and the layout files to the live mode."""

    PROFILE = {
        "version": 1,
        "workspaces": {
            "4": {"app": "a", "class": "A", "exec": "a"},
            "5": {"layout": "dwindle", "split": "columns", "children": [
                {"app": "b", "class": "B", "exec": "b"}, {"app": "c", "class": "C", "exec": "c"},
            ]},
        },
    }

    def setUp(self):
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.state_dir = os.path.join(self.tmp.name, "state")
        self.layouts_dir = os.path.join(self.tmp.name, "workspace-layouts")
        self.saved = (
            cli.STATE_DIR, cli.WORKSPACE_LAYOUTS_DIR, cli.INSTANCE, cli.eval_lua, cli.load_profile,
            cli.clients, cli.report_geometry,
        )
        self.saved_env = {
            key: os.environ.get(key)
            for key in ("OMARCHY_LAYOUT_FAKE_MONITORS", "OMARCHY_LAYOUT_PROFILE", "OMARCHY_LAYOUT_WORKSPACE_LAYOUTS_DIR")
        }
        self.saved_profile_path = cli.PROFILE_PATH
        for key in ("OMARCHY_LAYOUT_PROFILE", "OMARCHY_LAYOUT_WORKSPACE_LAYOUTS_DIR"):
            os.environ.pop(key, None)
        cli.PROFILE_PATH = None
        cli.STATE_DIR, cli.WORKSPACE_LAYOUTS_DIR, cli.INSTANCE = self.state_dir, self.layouts_dir, "test-session"
        self.evals = []
        cli.eval_lua = lambda lua: self.evals.append(lua) or True
        cli.load_profile = lambda: json.loads(json.dumps(self.PROFILE))

    def tearDown(self):
        (
            cli.STATE_DIR, cli.WORKSPACE_LAYOUTS_DIR, cli.INSTANCE, cli.eval_lua, cli.load_profile,
            cli.clients, cli.report_geometry,
        ) = self.saved
        cli.PROFILE_PATH = self.saved_profile_path
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def compile_for(self, mode, monitors):
        cli.write_compiled(cli.load_profile(), mode, dry_run=False)
        cli.write_workspace_layouts(cli.load_profile(), mode, dry_run=False)
        os.environ["OMARCHY_LAYOUT_FAKE_MONITORS"] = monitors

    def layout_file(self, workspace):
        with open(os.path.join(self.layouts_dir, f"{workspace}.lua")) as handle:
            return handle.read()

    def log(self):
        path = os.path.join(self.state_dir, "log")
        if not os.path.exists(path):
            return ""
        with open(path) as handle:
            return handle.read()

    def test_a_dock_after_a_panel_compile_switches_to_tiling(self):
        self.compile_for("internal", "eDP-1,DP-3")
        self.assertIn('layout = "scrolling"', self.layout_file("4"))

        self.assertEqual(cli.main(["mode-sync", "--quiet"]), 0)

        self.assertEqual(cli.compiled_mode(), "external")
        self.assertEqual(self.evals, [
            'hl.workspace_rule({ workspace = "4", layout = "lua:omarchy-layout" })',
            'hl.workspace_rule({ workspace = "5", layout = "dwindle" })',
        ])
        self.assertIn('layout = "lua:omarchy-layout"', self.layout_file("4"))
        self.assertNotIn("scrolling", self.layout_file("4"))
        self.assertIn('layout = "dwindle"', self.layout_file("5"))
        self.assertIn("mode-sync mode=external", self.log())

    def test_unplugging_switches_back_to_scrolling(self):
        self.compile_for("external", "eDP-1")
        cli.main(["mode-sync", "--quiet"])
        self.assertEqual(cli.compiled_mode(), "internal")
        self.assertIn('layout = "scrolling"', self.layout_file("4"))
        self.assertIn("mode-sync mode=internal", self.log())

    def test_an_agreeing_mode_is_a_no_op(self):
        self.compile_for("external", "eDP-1,DP-3")
        before = {name: os.stat(os.path.join(self.layouts_dir, name)).st_mtime_ns for name in os.listdir(self.layouts_dir)}
        compiled_before = os.stat(cli.compiled_file()).st_mtime_ns

        self.assertEqual(cli.main(["mode-sync", "--quiet"]), 0)

        self.assertEqual(self.evals, [])
        self.assertEqual(os.stat(cli.compiled_file()).st_mtime_ns, compiled_before)
        self.assertEqual(
            {name: os.stat(os.path.join(self.layouts_dir, name)).st_mtime_ns for name in os.listdir(self.layouts_dir)},
            before,
        )
        self.assertNotIn("mode-sync", self.log())

    def test_only_fallback_left_changes_nothing(self):
        self.compile_for("external", "FALLBACK")
        cli.main(["mode-sync", "--quiet"])
        self.assertEqual(self.evals, [])
        self.assertEqual(cli.compiled_mode(), "external")

    def test_apply_that_started_on_the_panel_syncs_when_the_dock_came_up_meanwhile(self):
        import argparse

        # apply compiled for the panel when it started; the dock was enabled while it ran.
        self.compile_for("internal", "eDP-1,DP-3")
        cli.clients = lambda: [
            {"class": klass, "mapped": True, "address": f"0x{i}", "workspace": {"id": int(ws), "name": ws}}
            for i, (klass, ws) in enumerate((("A", "4"), ("B", "5"), ("C", "5")))
        ]
        cli.report_geometry = lambda *args, **kwargs: 0
        args = argparse.Namespace(verbose=False, quiet=True, timeout=1, settle=0, watch=0, watch_cap=0)

        cli.apply_locked(args, cli.load_profile(), "internal", {"A", "B", "C"})

        self.assertEqual(cli.compiled_mode(), "external")
        self.assertIn('layout = "lua:omarchy-layout"', self.layout_file("4"))
        self.assertIn("mode-sync mode=external", self.log())

    def stub_session(self, placement):
        """Fake clients from (class, workspace) pairs, a fake mover, and no geometry report."""
        saved = (cli.clients, cli.move_window, cli.reconcile_arrivals)
        self.addCleanup(lambda: setattr(cli, "clients", saved[0]))
        self.addCleanup(lambda: setattr(cli, "move_window", saved[1]))
        self.addCleanup(lambda: setattr(cli, "reconcile_arrivals", saved[2]))
        self.placement = list(placement)
        self.moves = []

        def clients():
            return [
                {"class": klass, "mapped": True, "address": f"0x{i}", "workspace": {"id": -98 if ws.startswith("special:") else int(ws), "name": ws}}
                for i, (klass, ws) in enumerate(self.placement)
            ]

        def move_window(selector, workspace, timeout=30.0):
            self.moves.append((selector, workspace))
            index = int(selector.split("0x")[1])
            self.placement[index] = (self.placement[index][0], workspace)
            return True

        cli.clients, cli.move_window = clients, move_window
        cli.report_geometry = lambda *args, **kwargs: 0

    def test_a_panel_apply_then_a_dock_leaves_no_park(self):
        import argparse

        node = self.PROFILE["workspaces"]["5"]
        self.compile_for("internal", "eDP-1")
        self.stub_session((("A", "4"), ("B", "5"), ("C", "5")))
        args = argparse.Namespace(verbose=False, quiet=True, timeout=1, settle=0, watch=0, watch_cap=0)

        cli.apply_locked(args, cli.load_profile(), "internal", {"A", "B", "C"})

        self.assertTrue(os.path.exists(cli.assembled_flag("5")))
        self.assertTrue(os.path.exists(cli.applied_flag()))
        self.assertFalse(os.path.exists(cli.assembled_flag("4")))
        self.assertIn("ws 5: rules switched from the park to the workspace", self.log())

        # The dock comes up; a park rule from a load before the apply ended has parked C meanwhile.
        os.environ["OMARCHY_LAYOUT_FAKE_MONITORS"] = "eDP-1,DP-3"
        self.placement[2] = ("C", cli.PARK)
        self.evals.clear()

        self.assertEqual(cli.main(["mode-sync", "--quiet"]), 0)

        self.assertEqual(cli.compiled_mode(), "external")
        self.assertFalse(cli.parking("5", node, "external"))
        self.assertTrue(any('r.park["5"]' in lua and "set_enabled(false)" in lua for lua in self.evals))
        self.assertEqual(self.moves, [("address:0x2", "5")])
        self.assertIn("ws 5: C moved out of the park", self.log())
        self.assertFalse(os.path.exists(os.path.join(self.state_dir, "apply.lock")))

    def test_a_dock_login_still_parks_until_the_workspace_is_assembled(self):
        import argparse

        node = self.PROFILE["workspaces"]["5"]
        self.compile_for("external", "eDP-1,DP-3")
        self.stub_session((("A", "4"), ("B", cli.PARK), ("C", cli.PARK)))
        seen = []

        def reconcile(profile, wanted, launched, watch, cap, log, verbose):
            # What the run leaves for the assembly: the park still on, its windows still in it.
            seen.append((cli.parking("5", node, "external"), list(self.moves)))
            cli.release_park("5", node, verbose)  # how assemble_workspace ends
            return 0, 0

        cli.reconcile_arrivals = reconcile
        args = argparse.Namespace(verbose=False, quiet=True, timeout=1, settle=0, watch=0, watch_cap=0)

        self.assertTrue(cli.parking("5", node, "external"))
        cli.apply_locked(args, cli.load_profile(), "external", {"A", "B", "C"})

        # Parked for the whole run, even with --watch 0, until the assembly moved the windows in.
        self.assertEqual(seen, [(True, [])])
        self.assertEqual(sorted(self.moves), [("address:0x1", "5"), ("address:0x2", "5")])
        self.assertTrue(os.path.exists(cli.assembled_flag("5")))
        self.assertTrue(os.path.exists(cli.applied_flag()))
        self.assertFalse(cli.parking("5", node, "external"))
        self.assertEqual(self.log().count("ws 5: rules switched from the park"), 1)


if __name__ == "__main__":
    unittest.main()
