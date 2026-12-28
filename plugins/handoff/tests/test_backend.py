"""Run with `python3 -m unittest discover plugins/handoff/tests`. backend.py loaded by its path, as
a command copied out of the plugin loads it, with a `tmux`, a `ps` and a `claude` of the test's own
that answer from files and record what they were called with: every request, asked of the tmux
backend and of the background one. No pause is waited for: the module's `time.sleep` only records."""
import importlib.util
import inspect
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
BACKEND = PLUGIN / "scripts" / "backend.py"
PANES = "tmux list-panes -a -F #{pane_pid} #{pane_id} #{pane_in_mode}"
RULE = "─" * 20
SEP = "<|fk|>"
SID = "0a1b2c3d-0000-4000-8000-000000000001"
RUNNING = PLUGIN.parent / "board" / "tests" / "fixtures" / "running.ts"  # running.json, held to capacity.py's pass by test_capacity.py


def load():
    spec = importlib.util.spec_from_file_location("flowkit_backend", BACKEND)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "bin").mkdir()
        self.stub("tmux", f'echo "tmux $*" >> {d}/calls\n[ "$1" = -L ] && shift 2\n[ "$1" = -N ] && shift\n'
                          f'[ -f {d}/noserver ] && exit 1\ncase "$1" in\n'
                          f"has-session) [ -f {d}/nosession ] && exit 1;;\nshow-options) case \"$*\" in *@flowkit_first) cat {d}/first;; *) cat {d}/marker;; esac;;\n"
                          f"new-session) [ -f {d}/refuse ] && exit 1; rm -f {d}/nosession; echo @9;;\n"
                          f"list-panes) cat {d}/panes;;\ncapture-pane) cat {d}/screen;;\n"
                          f"display-message) case \"$*\" in *CLAUDE_CONFIG_DIR*) cat {d}/folder;; *) cat {d}/story;; esac;;\n"
                          f"list-windows) [ -f {d}/nosession ] && exit 1; cat {d}/windows;;\n"
                          f"list-clients) cat {d}/clients;;\nsend-keys) [ -f {d}/refuse ] && exit 1;;\nesac\nexit 0\n")
        self.stub("ps", f"cat {d}/ps\n")
        self.stub("claude", f'case "$1" in\nagents) echo "claude $*" >> {d}/calls; cat {d}/agents.json;;\n'
                            f'stop) echo "claude $*" >> {d}/calls; [ -f {d}/stopped.json ] && mv {d}/stopped.json {d}/agents.json;;\n'
                            f'*) echo "claude $* (in $(pwd -P))" >> {d}/calls; [ -f {d}/refuse ] && exit 1;;\nesac\nexit 0\n')
        for name in ("panes", "screen", "story", "clients", "ps", "windows", "marker", "first", "folder"):
            (d / name).write_text("")
        self.agents([])
        self.env = {"PATH": f"{d / 'bin'}:/usr/bin:/bin"}
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.slept = []
        self.b = load()
        self.b.time = mock.Mock(sleep=self.slept.append, time=time.time)  # its own pauses alone: subprocess sleeps while it waits, too
        self.b.STATE = d / "claude" / "flowkit" / "sessions.json"
        self.b.WORKSPACES = d / "workspaces.conf"  # never the user's own list

    def stub(self, name, body):
        path = self.tmp / "bin" / name
        path.write_text(f"#!/bin/sh\n{body}")
        path.chmod(0o755)

    def agents(self, rows):
        (self.tmp / "agents.json").write_text(json.dumps(rows))

    def calls(self):
        path = self.tmp / "calls"
        lines = path.read_text().splitlines() if path.exists() else []
        path.unlink(missing_ok=True)
        return lines

    def without(self, program):
        """The same world with that program not installed."""
        (self.tmp / "bin" / program).unlink()
        return mock.patch.dict(os.environ, {"PATH": str(self.tmp / "bin")})


class TmuxBackend(Case):
    def setUp(self):
        super().setUp()
        self.t = self.b.TMUX
        self.pane = self.b.Place("%7", False, None)

    def world(self, panes, processes):
        (self.tmp / "panes").write_text("".join(f"{row}\n" for row in panes))
        (self.tmp / "ps").write_text("".join(f"{pid} {parent}\n" for pid, parent in processes))

    def shows(self, *rows):
        (self.tmp / "screen").write_text("".join(f"{row}\n" for row in rows))

    def box(self, line, below=()):
        self.shows("an answer", f"\x1b[2m{RULE}\x1b[0m", line, f"\x1b[2m{RULE}\x1b[0m", *below)

    def test_available_follows_the_program(self):
        self.assertTrue(self.t.available())
        with self.without("tmux"):
            self.assertFalse(self.t.available())
            with self.assertRaises(OSError):
                self.t.locate(pid=100)

    def test_locate_finds_the_pane_through_the_parent_processes_and_says_copy_mode(self):
        self.world(["100 %1 0", "200 %2 1", "junk"], [(101, 100), (102, 101), (103, 102), (104, 103), (201, 200), (300, 1)])
        P = self.b.Place
        self.assertEqual(self.t.locate(pid=100), P("%1", False, None), "the pane's own process")
        self.assertEqual(self.calls(), [PANES])
        self.assertEqual(self.t.locate(pid=103), P("%1", False, None), "three processes below the pane's shell")
        self.assertIsNone(self.t.locate(pid=104), "four below is another program's child")
        self.assertEqual(self.t.locate(pid=201), P("%2", True, None), "in copy mode")
        self.assertTrue(self.t.locate(pid=201).copy)
        for pid in (300, 999, None):
            self.assertIsNone(self.t.locate(pid=pid))
        self.assertIsNone(self.t.locate(sid=SID, name="st-report"), "a pane is found by the process alone")

    def test_a_place_given_by_its_id_is_asked_for_its_copy_mode(self):
        self.world(["100 %1 0", "200 %2 1"], [])
        P = self.b.Place
        self.assertEqual([self.t.place(pane) for pane in ("%1", "%2", "%9")],
                         [P("%1", False, None), P("%2", True, None), P("%9", False, None)], "one tmux does not list is in none")
        self.assertEqual(self.calls(), [PANES] * 3)
        self.assertEqual(self.b.Backend().place("x"), P("x", False, None), "a backend with no copy mode")

    def test_one_finder_reads_the_panes_once_for_any_number_of_sessions(self):
        self.world(["100 %1 0", "200 %2 0"], [(101, 100), (201, 200)])
        find = self.t.finder()
        self.assertEqual([find(pid) and find(pid).id for pid in (101, 201, 5, 101)], ["%1", "%2", None, "%1"])
        self.assertEqual(self.calls(), [PANES])

    def test_here_is_the_pane_of_this_process(self):
        self.assertIsNone(self.t.here())
        with mock.patch.dict(os.environ, {"TMUX_PANE": "%3"}):
            self.assertEqual(self.t.here(), self.b.Place("%3", False, None))
        self.assertEqual(self.calls(), [])

    def test_another_server_is_asked_through_its_socket(self):
        with mock.patch.dict(os.environ, {"FLOWKIT_TMUX_SOCKET": "flowkit-x"}):
            self.t.last_input()
        self.assertEqual(self.calls(), ["tmux -L flowkit-x list-clients -F #{client_activity}"])

    def test_screen_tells_what_is_typed_from_what_is_suggested(self):
        self.box("\x1b[39m❯\xa0\x1b[2mship it\x1b[0m")
        rows = self.t.screen(self.pane)
        self.assertEqual(self.calls(), ["tmux capture-pane -p -e -t %7"])
        self.assertEqual(rows[0], ("an answer", "an answer"))
        self.assertEqual(rows[1], (RULE, " " * 20), "a dim rule is no text")
        self.assertEqual(rows[2], ("❯\xa0ship it", "❯\xa0       "))
        self.assertEqual(self.b.drafted(rows[2]), "")
        self.assertEqual(self.b.drafted(self.b.rows("❯ typed \x1b[2mand dim\x1b[0m")[0]), "typed")
        # an attribute holds over the end of a row until it is changed
        self.assertEqual(self.b.rows("\x1b[2mdim\nstill dim\x1b[22m plain")[1], ("still dim plain", "          plain"))

    def test_bottom_is_the_last_rows_without_the_blank_ones(self):
        self.shows(*(f"row {n}" for n in range(1, 13)), "", "  ")
        self.assertEqual(self.t.bottom(self.pane), [f"row {n}" for n in range(5, 13)])
        self.assertEqual(self.calls(), ["tmux capture-pane -p -t %7"])

    def test_parked_and_draft_read_the_prompt_box(self):
        for line, below, why, what in (
                ("\x1b[39m❯\xa0", (), "", "an empty box"),
                ("\x1b[39m❯\xa0\x1b[2mship it\x1b[0m", (), "", "a suggestion"),
                ("\x1b[39m❯\xa0\x1b[7mO\x1b[0;2mnce fixed, send a message\x1b[0m", (), "",
                 "Claude Code 2.1.353's hint after a login stop, its cursor on the first letter"),
                ("\x1b[39m❯\xa0\x1b[7mO\x1b[0m", (), "draft", "one letter typed, the cursor on it"),
                ("\x1b[39m❯\xa0/mod\x1b[7me\x1b[0;2ml\x1b[0m", (), "draft", "a word typed, its completion after it"),
                ("\x1b[39m❯\xa0half typed", (), "draft", "a draft"),
                ("\x1b[39m❯\xa0", ("  \x1b[2mEnter to confirm · Esc to cancel\x1b[0m",), "dialog", "a dialog below the box"),
                ("\x1b[39m❯\xa0half typed", ("❯ 1. Yes", "  2. No"), "dialog", "a menu wins over a draft")):
            self.box(line, below)
            self.assertEqual((self.t.parked(self.pane), self.t.parked("%7")), (why, why), what)
            self.assertEqual(self.t.draft(self.pane), why == "draft" or "half typed" in line, what)
        self.shows("$ a bare shell")
        self.assertEqual((self.t.parked(self.pane), self.t.draft(self.pane)), ("no prompt box", False))
        self.assertEqual(set(self.calls()), {"tmux capture-pane -p -e -t %7"})

    def test_a_line_is_one_tmux_call(self):
        self.assertEqual(self.t.type(self.pane, "carry on"), "")
        self.assertEqual(self.t.type("%7", "carry on", self.b.LINE), "", "a bare pane id is a place")
        line = "tmux send-keys -t %7 -l -- carry on ; run-shell sleep 0.5 ; send-keys -t %7 Enter"
        self.assertEqual(self.calls(), [line, line])
        self.assertEqual(self.t.type(self.pane, "closed s1", self.b.OVER), "")
        self.assertEqual(self.calls(), ["tmux send-keys -t %7 C-u ; send-keys -t %7 -l -- closed s1 ; run-shell sleep 0.5 ; "
                                        "send-keys -t %7 Enter"])
        (self.tmp / "refuse").write_text("")
        self.assertEqual([self.t.type(self.pane, "x", how) for how in (self.b.LINE, self.b.OVER)], ["not typed"] * 2)
        self.assertEqual(self.slept, [], "the pause before Enter is tmux's")

    def test_a_last_semicolon_is_sent_as_its_key(self):
        """tmux takes a `;` that ends an argument for the end of a command: `done;` was typed as `done`."""
        enter = "; run-shell sleep 0.5 ; send-keys -t %7 Enter"
        for text, sent in (("done;", "send-keys -t %7 -l -- done ; send-keys -t %7 -H 3b"),
                           (";", "send-keys -t %7 -H 3b"),
                           ("a;b;;", "send-keys -t %7 -l -- a;b ; send-keys -t %7 -H 3b 3b"),
                           ("in;side", "send-keys -t %7 -l -- in;side")):
            self.assertEqual(self.t.type(self.pane, text), "")
            self.assertEqual(self.calls(), [f"tmux {sent} {enter}"], text)
        self.assertEqual(self.t.type(self.pane, ";", self.b.OVER), "")
        self.assertEqual(self.calls(), [f"tmux send-keys -t %7 C-u ; send-keys -t %7 -H 3b {enter}"])

    def test_a_text_of_several_lines_is_one_paste_then_enter(self):
        paste = (f"load-buffer -b flowkit-{os.getpid()} - ; paste-buffer -d -p -b flowkit-{os.getpid()} -t %7 ; "
                 "run-shell sleep 0.5 ; send-keys -t %7 Enter")
        self.assertEqual(self.t.type(self.pane, "one\ntwo;\n-three;"), "")
        self.assertEqual(self.calls(), [f"tmux {paste}"], "the text goes in on tmux's standard input: none of it is an argument")
        self.assertEqual(self.t.type(self.pane, "one\ntwo", self.b.OVER), "")
        self.assertEqual(self.calls(), [f"tmux send-keys -t %7 C-u ; {paste}"])
        self.box("\x1b[39m❯\xa0mine")
        self.assertEqual((self.t.type(self.pane, "one\ntwo", self.b.FREE), self.calls()), ("draft", ["tmux capture-pane -p -e -t %7"]))
        (self.tmp / "noserver").write_text("")
        self.assertEqual(self.t.type(self.pane, "one\ntwo"), "not typed")
        self.assertEqual(self.calls(), [f"tmux {paste}", f"tmux delete-buffer -b flowkit-{os.getpid()}"],
                         "the paste would have taken the buffer away")

    def test_keys_are_pressed_one_after_the_other_in_one_call(self):
        self.assertEqual(sorted(self.b.KEYS), sorted([*"0123456789", "backspace", "down", "enter", "escape", "left", "right",
                                                      "space", "tab", "up"]))
        self.assertEqual(self.t.key(self.pane, ["2"]), "")
        self.assertEqual(self.t.key("%7", ["down", "escape", "enter"]), "")
        self.assertEqual(self.calls(), ["tmux send-keys -t %7 2", "tmux send-keys -t %7 Down ; run-shell sleep 0.5 ; "
                                        "send-keys -t %7 Escape ; run-shell sleep 0.5 ; send-keys -t %7 Enter"])
        self.assertEqual(self.t.key(self.pane, list(self.b.KEYS)), "")
        self.assertEqual(re.findall(r"send-keys -t %7 (\S+)", self.calls()[0]),
                         ["Enter", "Escape", "Tab", "Space", "BSpace", "Up", "Down", "Left", "Right", *"0123456789"])
        self.assertEqual((self.t.key(self.b.Place("%7", True, None), ["enter"]), self.calls()), ("copy mode", []))
        (self.tmp / "refuse").write_text("")
        self.assertEqual(self.t.key(self.pane, ["enter"]), "not typed")

    def test_a_key_s_bytes_go_in_one_send_keys(self):
        self.assertEqual((self.t.raw(self.pane, b"\x1b[A"), self.t.raw("%7", "\u00e9".encode()), self.t.raw(self.pane, b"\x00")), ("",) * 3)
        self.assertEqual(self.calls(), ["tmux send-keys -t %7 -H 1b 5b 41", "tmux send-keys -t %7 -H c3 a9", "tmux send-keys -t %7 -H 00"])
        self.assertEqual((self.t.raw(self.b.Place("%7", True, None), b"x"), self.calls()), ("copy mode", []))
        (self.tmp / "refuse").write_text("")
        self.assertEqual(self.t.raw(self.pane, b"x"), "not typed")

    def test_a_shot_is_the_pane_s_size_its_cursor_and_its_rows_from_one_call(self):
        (self.tmp / "story").write_text("20 3 2 1 1\n\x1b[1mone\x1b[0m\n> \n\n")  # tmux answers both commands of the call
        shot = self.t.shot(self.pane)
        self.assertEqual(shot, self.b.Shot(20, 3, 2, 1, True, ("\x1b[1mone\x1b[0m", "> ", "")))
        self.assertEqual(self.calls(), ["tmux display-message -p -t %7 #{pane_width} #{pane_height} #{cursor_x} #{cursor_y} "
                                        "#{cursor_flag} ; capture-pane -p -e -N -t %7"])
        (self.tmp / "story").write_text("20 3 20 0 0\nonly one row\n")
        self.assertEqual(self.t.shot("%7"), self.b.Shot(20, 3, 19, 0, False, ("only one row", "", "")),
                         "behind a full row the cursor waits on the last column; a row tmux did not print is an empty one")
        for none in ("", "no pane\n", "20 3 2 1\nrow\n"):
            (self.tmp / "story").write_text(none)
            self.assertIsNone(self.t.shot(self.pane), none)
        (self.tmp / "story").write_text("20 3 2 1 1\n\n\n\n")
        (self.tmp / "noserver").write_text("")
        self.assertIsNone(self.t.shot(self.pane), "a pane tmux does not have, a server that is gone")

    def test_what_is_drawn_puts_back_what_the_rows_before_left_set(self):
        """tmux writes a change of attributes once: a block of two rows as wide as the screen has
        its colour on the first row alone, and a row is erased with the attributes off."""
        shot = self.b.Shot(4, 4, 2, 3, True, ("\x1b[1m\x1b[44mAAAA", "BBBB", "\x1b[0;2m\x1b[31mdim\x1b[0m", "> "))
        self.assertEqual(self.b.drawn(shot), "\x1b[?25l\x1b)0\x0f\x1b[H"
                                             "\x1b[0m\x1b[2K\x1b[1m\x1b[44mAAAA\r\n"
                                             "\x1b[0m\x1b[2K\x1b[1;44mBBBB\r\n"
                                             "\x1b[0m\x1b[2K\x1b[1;44m\x1b[0;2m\x1b[31mdim\x1b[0m\r\n"
                                             "\x1b[0m\x1b[2K> "
                                             "\x1b[0m\x1b[4;3H\x1b[?25h")
        self.assertEqual(self.b.drawn(self.b.Shot(4, 1, 0, 0, False, ("",))), "\x1b[?25l\x1b)0\x0f\x1b[H\x1b[0m\x1b[2K\x1b[0m\x1b[1;1H",
                         "a hidden cursor stays hidden")
        link = "\x1b]8;;https://example.test/5:3\x1b\\5:3\x1b]8;;\x1b\\"
        self.assertEqual(self.b.drawn(self.b.Shot(4, 2, 0, 0, False, ("\x1b[1;5:3mover", "\x1b[4:3mline" + link))),
                         "\x1b[?25l\x1b)0\x0f\x1b[H\x1b[0m\x1b[2K\x1b[1;53mover\r\n\x1b[0m\x1b[2K\x1b[1;53m\x1b[4:3mline" + link + "\x1b[0m\x1b[1;1H",
                         "overline is written 53, on the row and where the next row puts it back; a text and a link's address stay")
        for row, left in (("\x1b[1m\x1b[31mred", "1;31"), ("\x1b[1;31;44mx", "1;31;44"), ("\x1b[31mred\x1b[39m", ""),
                          ("\x1b[1mbold\x1b[0m", ""), ("\x1b[1mbold\x1b[m", ""), ("\x1b[31m\x1b[32mgreen", "32"),
                          ("\x1b[38;5;196m\x1b[48;2;1;2;3mx", "38;5;196;48;2;1;2;3"), ("\x1b[38;5;196;1mx", "38;5;196;1"),
                          ("\x1b[38:5:196mx\x1b[91my", "91"), ("\x1b[4:3m\x1b[58;5;9mx", "4:3;58;5;9"),
                          ("\x1b[58;2;1;2;3m\x1b[59mx", ""), ("\x1b[1m\x1b[2m\x1b[1mx", "2;1"), ("\x1b[1;22mx", "1;22"),
                          ("\x1b[44m\x1b[49m\x1b[104mx", "104"), ("\x1b[7m\x1b[0;3mx", "3"), ("\x1b[53m\x1b[4:2mx", "53;4:2"),
                          ("\x1b]8;;https://example.test\x1b\\link\x1b]8;;\x1b\\ \x1b[2Kx", "")):
            paint = {}
            self.b.carry(paint, row)
            self.assertEqual(";".join(paint.values()), left, row)

    def test_the_rows_above_a_pane_s_screen_are_the_ones_nearest_it(self):
        (self.tmp / "story").write_text("7\nfifth\nsixth\n\nseventh\n")  # what tmux keeps, then the capture
        self.assertEqual(self.t.above(self.pane, 4), ["fifth", "sixth", "", "seventh"])
        self.assertEqual(self.calls(), ["tmux display-message -p -t %7 #{history_size} ; capture-pane -p -t %7 -S -4 -E -1"])
        (self.tmp / "story").write_text("2\nfirst\nsecond\n")
        self.assertEqual(self.t.above("%7", 500), ["first", "second"], "tmux keeps fewer than were asked for")
        (self.tmp / "story").write_text("0\nthe screen's first row\n")
        self.assertEqual(self.t.above(self.pane, 5), [], "none kept: the row tmux prints then is the screen's own")
        for none in ("", "no pane\n"):
            (self.tmp / "story").write_text(none)
            self.assertIsNone(self.t.above(self.pane, 5), none)
        (self.tmp / "story").write_text("2\nfirst\nsecond\n")
        (self.tmp / "noserver").write_text("")
        self.assertIsNone(self.t.above(self.pane, 5))

    def test_a_session_of_a_remote_control_bridge_is_never_found_in_the_bridge_s_pane(self):
        """A Projects thread runs under `claude remote-control` with no terminal of its own: the pane
        above it is the bridge's. Two signs: a bridge among the processes above it, and the bridge's
        `--sdk-url` on its own command line."""
        (self.tmp / "panes").write_text("100 %1 0\n")
        (self.tmp / "ps").write_text(
            "100 1 -zsh\n"
            "101 100 claude remote-control --name demo\n"
            "102 101 claude --print --sdk-url wss://example.test/v1/session/abc --model x\n"
            "103 102 /bin/zsh -c claude -p hi\n"
            "104 103 claude -p hi\n"
            "110 100 claude --print --sdk-url=https://example.test/v1/session/abc\n"
            "120 100 claude --remote-control --model x a prompt that names claude remote-control and --sdk-url both\n"
            "121 100 claude --model x a prompt that quotes the flag (as a bridge writes it): --sdk-url wss://example.test/x\n"
            "130 100 /Users/me/.local/bin/claude remote-control\n"
            "131 130 claude --print\n"
            "140 100\n")
        table = self.b.processes()
        self.assertEqual(table[102], (101, "claude --print --sdk-url wss://example.test/v1/session/abc --model x"))
        self.assertEqual(table[140], (100, ""), "a row with no command line, as a ps of a test's own prints it")
        self.assertEqual({pid: self.b.thread(pid, table) for pid in (100, 101, 102, 104, 110, 120, 121, 131, 140, 999)},
                         {100: 0, 101: 0, 102: 2, 104: 1, 110: 1, 120: 0, 121: 0, 131: 1, 140: 0, 999: 0})
        P, thread = self.b.Place, self.b.Place(SID, False, None)
        for pid, pane, remote, why in ((102, None, thread, "both signs: a thread, its own id is its place"),
                                       (104, None, None, "what a thread started: not the bridge's pane, and no thread"),
                                       (110, None, None, "the bridge's flag alone"), (131, None, None, "a bridge above it alone"),
                                       (101, P("%1", False, None), None, "the bridge itself runs in its pane"),
                                       (120, P("%1", False, None), None, "Remote Control switched on is no bridge"),
                                       (121, P("%1", False, None), None, "a prompt that quotes the flag is no sign"),
                                       (140, P("%1", False, None), None, "no sign")):
            self.assertEqual((self.t.locate(pid=pid), self.b.REMOTE.locate(pid=pid, sid=SID)), (pane, remote), why)
        self.assertEqual((self.b.REMOTE.locate(pid=102), self.b.REMOTE.locate(sid=SID)), (None, None), "by its process and its id")
        R = self.b.REMOTE
        self.assertEqual((R.name, R.screen(thread), R.parked(thread), R.type(thread, "a line"), R.key(thread, ["enter"]),
                          R.pick(thread), R.places()), ("remote", [], "no prompt box", "no prompt box", "not typed", False, []))

    def test_a_line_for_a_free_box_is_refused_where_something_is_in_its_way(self):
        for how in (self.b.FREE, self.b.COMMAND):
            self.box("\x1b[39m❯\xa0")
            self.assertEqual(self.t.type(self.b.Place("%7", True, None), "/remote-control", how), "copy mode")
            self.assertEqual(self.calls(), [], "copy mode is known from locate: nothing is asked")
            for line, below, why in (("\x1b[39m❯\xa0mine", (), "draft"), ("\x1b[39m❯\xa0", ("Esc to cancel",), "dialog")):
                self.box(line, below)
                self.assertEqual(self.t.type(self.pane, "/remote-control", how), why)
            self.shows("$")
            self.assertEqual(self.t.type(self.pane, "/remote-control", how), "no prompt box")
            self.assertEqual(self.calls(), ["tmux capture-pane -p -e -t %7"] * 3, "and nothing is typed")
            self.box("\x1b[39m❯\xa0\x1b[2ma suggestion\x1b[0m")
            self.assertEqual(self.t.type(self.pane, "/remote-control", how), "")
            self.assertEqual(self.calls(), ["tmux capture-pane -p -e -t %7", "tmux send-keys -t %7 -l -- /remote-control ; "
                                            "run-shell sleep 0.5 ; send-keys -t %7 Enter"])
            (self.tmp / "refuse").write_text("")
            self.assertEqual(self.t.type(self.pane, "/remote-control", how), "not typed")
            (self.tmp / "refuse").unlink()
            self.calls()

    def test_escape_first_ends_the_question_then_types_over_what_is_there(self):
        asked = []
        self.assertEqual(self.t.type(self.pane, "away: carry on", self.b.ESCAPE, settled=lambda: asked.append(1) or True), "")
        self.assertEqual(self.calls(), ["tmux send-keys -t %7 Escape", "tmux send-keys -t %7 C-u ; send-keys -t %7 -l -- "
                                        "away: carry on ; run-shell sleep 0.5 ; send-keys -t %7 Enter"])
        self.assertEqual((asked, self.slept), ([1], [self.b.PAUSE]), "asked once, after the Escape")
        self.assertEqual(self.t.type(self.pane, "away: carry on", self.b.ESCAPE, settled=lambda: False), "not settled")
        self.assertEqual(self.calls(), ["tmux send-keys -t %7 Escape"], "a session still on its question gets no line")
        self.assertEqual(self.t.type(self.pane, "away: carry on", self.b.ESCAPE), "", "nothing to wait for")
        self.assertEqual(len(self.calls()), 2)

    def test_escape_alone_story_and_the_last_input(self):
        self.assertTrue(self.t.escape(self.pane))
        self.assertEqual(self.calls(), ["tmux send-keys -t %7 Escape"])
        (self.tmp / "refuse").write_text("")
        self.assertFalse(self.t.escape(self.pane))
        (self.tmp / "story").write_text(f"my-story{SEP}\n")
        self.assertEqual(self.t.story(self.pane), "my-story", "a session that registered nothing: what its tab is marked with")
        self.assertEqual(self.calls()[-1], f"tmux display-message -p -t %7 #{{@flowkit_story}}{SEP}#{{@flowkit_adhoc}}")
        self.assertEqual(self.t.marked("%7"), ("my-story", False))
        (self.tmp / "story").write_text(f"{SEP}adhoc\n")
        self.assertEqual((self.t.story("%7"), self.t.marked("%7")), ("", ("", True)))
        self.calls()
        self.b.register(SID, "tmux", "%7", "its-story")
        self.assertEqual((self.t.story(self.pane), self.t.story("%7"), self.calls()), ("its-story", "its-story", []),
                         "registered: the file answers and tmux is not asked")
        (self.tmp / "story").write_text("work\n")
        self.assertEqual(self.t.session(), "work")
        self.calls()
        self.assertIsNone(self.t.last_input(), "no client attached")
        (self.tmp / "clients").write_text("1700000000\n1700000300\n\n")
        self.assertEqual(self.t.last_input(), 1700000300)

    def test_looked_at_is_the_pane_each_attached_client_shows(self):
        self.assertEqual(self.t.looked_at(), {}, "no client attached")
        (self.tmp / "clients").write_text(f"%3{SEP}1700000000\n%3{SEP}1700000300\n%5{SEP}1700000100\n%6{SEP}\n")
        self.assertEqual(self.t.looked_at(), {"%3": 1700000300, "%5": 1700000100})
        self.assertEqual(self.calls()[-1], f"tmux list-clients -F #{{pane_id}}{SEP}#{{client_activity}}")
        self.assertIsNone(self.b.Backend().looked_at(), "a backend that cannot tell")


    def test_places_lists_every_pane_with_what_tmux_keeps_for_it(self):
        row = ["900", "%1", "work", "@1", "1", "my-story", "2", "2.1.328", "my-story", "my-story", "1", "1700000000", "", ""]
        (self.tmp / "panes").write_text(SEP.join(row) + "\n\n")
        keys = ("pid", "id", "sess", "wid", "widx", "wname", "pidx", "cmd", "story", "slug", "hold", "born", "rung", "parked")
        self.assertEqual(self.t.places(), [dict(zip(keys, row))])
        self.assertEqual(len(self.calls()), 1)
        # a pane's title is the user's, or a program's: the last field, whole whatever it holds
        title = f"vim | notes  \x1f {SEP} a{SEP}"
        (self.tmp / "panes").write_text(SEP.join(["900", "%1", "work", "@1", "1", "my tab", *row[6:], title]) + "\n")
        self.assertEqual(self.t.places(), [{**dict(zip(keys, row)), "wname": "my tab", "title": title}])

    def test_label_writes_what_differs_from_what_is_shown_in_one_call(self):
        shown = [("p", "%1", "idle"), ("p", "%2", "waiting"), ("p", "%3", ""), ("p", "%4", "idle"),
                 ("w", "@1", "1", "running"), ("w", "@2", "", "done"), ("w", "@3", "", ""), ("w", "@4", "2", "error")]
        (self.tmp / "panes").write_text("".join(SEP.join(row) + "\n" for row in shown))
        self.t.label({"%1": "working", "%3": "idle", "%4": "idle"}, {"@1": (1, "needs you"), "@3": (2, ""), "@4": (2, "error")})
        self.assertEqual(self.calls()[1:], [
            "tmux set-option -p -t %1 @flowkit_state working ; set-option -p -u -t %2 @flowkit_state ; "
            "set-option -p -t %3 @flowkit_state idle ; set-option -w -t @1 @flowkit_tab needs you ; "
            "set-option -w -u -t @2 @flowkit_tab ; set-option -w -t @3 @flowkit_wait 2"])
        self.t.label({"%1": "idle", "%2": "waiting", "%4": "idle"}, {"@1": (1, "running"), "@2": (0, "done"), "@4": (2, "error")})
        self.assertEqual(len(self.calls()), 1, "nothing differs: the reading alone")

    def test_close_and_pick(self):
        self.assertTrue(self.t.close(self.pane))
        self.assertTrue(self.t.pick("%7", "/dev/ttys001"))
        self.assertTrue(self.t.pick(self.pane))
        self.assertEqual(self.calls(), ["tmux kill-pane -t %7", "tmux switch-client -c /dev/ttys001 -t %7",
                                        "tmux switch-client -t %7"])


class BackgroundBackend(Case):
    def setUp(self):
        super().setUp()
        self.g = self.b.BACKGROUND
        self.repo = self.tmp / "repo"
        self.repo.mkdir()

    def row(self, **more):
        return {"kind": "background", "name": "st-report", "id": "b1", "sessionId": SID, "cwd": str(self.repo),
                "startedAt": 5, **more}

    def place(self, **more):
        self.agents([self.row(**more)])
        found = self.g.locate(sid=SID)
        self.calls()
        return found

    def resume(self, text):
        return f"claude --bg --resume {SID} {text} (in {self.repo.resolve()})"

    def test_available_follows_the_program(self):
        self.assertTrue(self.g.available())
        with self.without("claude"):
            self.assertFalse(self.g.available())
            with self.assertRaises(OSError):
                self.g.locate(sid=SID)

    def test_locate_is_the_newest_entry_by_session_id_or_name_stopped_ones_too(self):
        old, new = self.row(startedAt=1, id="b0"), self.row(startedAt=9, id="b2", pid=4242, status="idle")
        other = self.row(sessionId="other", name="st-s2", id="b3")
        self.agents([old, {**new, "kind": "interactive", "id": "i1", "startedAt": 99}, new, other, "junk"])
        found = self.g.locate(sid=SID)
        self.assertEqual(found, self.b.Place(SID, False, new))
        self.assertFalse(found.copy, "a background session has no copy mode")
        self.assertEqual(self.calls(), ["claude agents --json --all"])
        self.assertEqual(self.g.locate(name="st-report").row["id"], "b2")
        self.assertEqual(self.g.locate(sid="other", name="st-report").row["id"], "b3", "a session id wins over a name")
        self.assertEqual(self.g.locate(pid=4242, name="st-s2").row["id"], "b3", "never by a process")
        self.assertIsNone(self.g.locate(name="gone-report"))
        self.calls()
        self.assertIsNone(self.g.locate(pid=4242))
        self.assertEqual(self.calls(), [], "nothing to look for")
        (self.tmp / "agents.json").write_text("{")
        with self.assertRaises(ValueError):
            self.g.locate(sid=SID)

    def test_it_has_no_screen_no_story_and_no_terminal(self):
        place = self.place(status="idle", pid=4242)
        self.assertEqual((self.g.here(), self.g.screen(place), self.g.bottom(place), self.g.parked(place), self.g.draft(place),
                          self.g.escape(place), self.g.story(place), self.g.last_input(), self.g.places(),
                          self.g.label({}, {}), self.g.close(place), self.g.pick(place)),
                         (None, [], [], "", False, False, "", None, [], None, False, False))
        self.assertEqual(self.calls(), [])
        self.b.register(SID, "background", SID, "night-story")
        self.assertEqual(self.g.story(place), "night-story", "once something registered it: the file is the same for both")

    def test_a_line_resumes_a_stopped_session_under_its_own_id(self):
        place = self.place()
        for how in (self.b.LINE, self.b.OVER, self.b.FREE, self.b.ESCAPE):
            self.assertEqual(self.g.type(place, "closed s1", how), "", how)
            self.assertEqual(self.calls(), [self.resume("closed s1")], "no process to stop")
        self.assertEqual(self.slept, [])
        (self.tmp / "refuse").write_text("")
        self.assertEqual(self.g.type(place, "closed s1"), "not typed")

    def test_what_claude_said_to_a_resume_comes_with_the_answer(self):
        self.stub("claude", "echo 'resumed as a copy under a new id'; echo 'and a warning' >&2\n")
        typed = self.g.type(self.b.Place(SID, False, self.row()), "closed s1")
        self.assertEqual((typed, typed.said.splitlines()), ("", ["resumed as a copy under a new id", "and a warning"]))
        self.assertEqual(getattr(self.b.TMUX.type("%7", "a line"), "said", ""), "", "tmux says nothing")

    def test_a_live_session_is_stopped_first_and_resumed_once_its_process_is_gone(self):
        place = self.place(pid=4242, status="idle")
        (self.tmp / "stopped.json").write_text(json.dumps([self.row()]))
        self.assertEqual(self.g.type(place, "closed s1", self.b.FREE), "")
        self.assertEqual(self.calls(), ["claude stop b1", "claude agents --json --all", self.resume("closed s1")])
        self.assertEqual(self.slept, [self.b.PAUSE])
        place = self.place(pid=4242, status="idle")
        self.slept.clear()
        self.assertEqual(self.g.type(place, "closed s1"), "not stopped", "the process stays: a resume would start a copy")
        calls = self.calls()
        self.assertEqual((calls[0], set(calls[1:])), ("claude stop b1", {"claude agents --json --all"}))
        self.assertEqual(sum(self.slept), self.b.STOPPING)

    def test_a_session_on_a_question_is_left_alone_unless_escape_is_asked_for(self):
        for waiting in ({"status": "waiting"}, {"state": "blocked"}):
            place = self.place(pid=4242, **waiting)
            self.assertEqual(self.g.type(place, "closed s1", self.b.FREE), "waiting")
            self.assertEqual(self.calls(), [], "a stop would throw its question away")
        place = self.place(pid=4242, status="waiting")
        (self.tmp / "stopped.json").write_text(json.dumps([self.row()]))
        self.assertEqual(self.g.type(place, "away: carry on", self.b.ESCAPE), "")
        self.assertEqual(self.calls(), ["claude stop b1", "claude agents --json --all", self.resume("away: carry on")])
        self.assertEqual(self.slept, [self.b.PAUSE, self.b.GRACE], "a resume right after the stop starts a copy")

    def test_a_command_has_no_prompt_box_to_go_into(self):
        place = self.place(status="idle", pid=4242)
        self.assertEqual(self.g.type(place, "/remote-control", self.b.COMMAND), "no prompt box")
        self.assertEqual(self.calls(), [])


class Both(Case):
    def test_mode_is_busy_waiting_or_idle_for_either(self):
        for row, want in (({"kind": "interactive", "status": "busy"}, "busy"),
                          ({"kind": "interactive", "status": "waiting"}, "waiting"),
                          ({"kind": "interactive", "status": "idle"}, "idle"),
                          ({"kind": "background", "status": "idle", "state": "working"}, "idle"),
                          ({"kind": "background", "state": "working"}, "busy"),
                          ({"kind": "background", "state": "blocked"}, "waiting"),
                          ({"kind": "background", "state": "done"}, "idle"), ({"kind": "background"}, "idle")):
            self.assertEqual(self.b.mode(row), want, row)

    def test_watches_reads_running_json_as_the_pass_writes_it(self):
        data = json.loads(RUNNING.read_text().split("\nexport default ", 1)[1])
        self.b.RUNNING = self.tmp / "claude" / "capacity" / "running.json"
        self.b.RUNNING.parent.mkdir(parents=True)
        self.b.RUNNING.write_text(json.dumps(data))
        (self.tmp / "claude" / "sessions").mkdir()
        (pid, entry), = data["background"].items()
        record = lambda at: (self.tmp / "claude" / "sessions" / f"{pid}.json").write_text(json.dumps(
            {"pid": int(pid), "sessionId": entry["session"], "status": "shell", "statusUpdatedAt": at}))
        row = {"name": "coord-1", "kind": "interactive", "status": "busy", "sessionId": entry["session"], "pid": int(pid)}
        record(entry["statusAt"])
        self.assertEqual(self.b.watches(row, data["at"]), 1, "busy with only a Monitor")
        record(entry["statusAt"] + 1)
        self.assertEqual(self.b.watches(row, data["at"]), 0, "its record moved since the pass: a turn")

    def test_agents_is_claudes_own_list(self):
        self.agents([{"name": "s1"}])
        self.assertEqual((self.b.agents(), self.b.agents("--all")), ([{"name": "s1"}],) * 2)
        self.assertEqual(self.calls(), ["claude agents --json", "claude agents --json --all"])
        (self.tmp / "agents.json").write_text("")
        with self.assertRaises(ValueError):
            self.b.agents()

    def test_the_two_backends_answer_the_same_requests(self):
        requests = sorted(name for name, value in vars(self.b.Backend).items() if inspect.isfunction(value))
        self.assertEqual(requests, ["above", "absent", "available", "beside", "bottom", "close", "draft", "escape", "here", "key",
                                    "label", "last_input", "locate", "looked_at", "open", "parked", "pick", "place", "places", "plan", "raw",
                                    "screen", "shot", "story", "target", "type"])
        for backend in (self.b.TMUX, self.b.BACKGROUND, self.b.REMOTE):
            for name in requests:
                self.assertEqual(inspect.signature(getattr(backend, name)), inspect.signature(getattr(self.b.Backend(), name)),
                                 f"{backend.name}.{name}")
        self.assertEqual({self.b.LINE, self.b.OVER, self.b.FREE, self.b.ESCAPE, self.b.COMMAND},
                         {"line", "over", "free", "escape", "command"})

    def test_no_request_names_a_tmux_option(self):
        """What a session's window is marked with is tmux's way of keeping it, not a part of what
        is asked: the description and the requests' arguments name none."""
        self.assertNotIn("@", self.b.__doc__)
        for name, value in vars(self.b.Backend).items():
            if inspect.isfunction(value):
                self.assertFalse([p for p in inspect.signature(value).parameters if "option" in p], name)
        for backend in (self.b.Backend, self.b.Tmux):
            self.assertNotIn("@", inspect.getsource(backend.story), "a session's story is what it registered")

    def test_handoff_py_and_the_commands_reach_a_session_only_through_this_file(self):
        for path in ("scripts/handoff.py", "bin/flowkit-away", "bin/flowkit-tmux", "bin/flowkit-spawn",
                     "bin/flowkit-session", "bin/flowkit-launch"):
            found = re.findall(r'\[\s*"(?:tmux|claude)"|(?<![.\w])tmux\(|send-keys|capture-pane|list-panes|list-clients|'
                               r'show-options|@flowkit_|@cc_hold|"--bg"|"--resume"|new-window|split-window|list-windows|'
                               r'select-layout|list-sessions|display-message|set-option|claude --bg \$',
                               (PLUGIN / path).read_text())
            self.assertEqual(found, [], path)


class State(Case):
    """The file that keeps what flowkit knows of a session and no backend has to keep for it."""

    def sessions(self):
        return self.b.kept()["sessions"]

    def gone(self):
        """The pid of a process that has ended."""
        done = subprocess.Popen([sys.executable, "-c", "pass"])
        done.wait()
        return done.pid

    def test_a_session_registers_and_its_entry_is_read(self):
        self.assertEqual(self.b.kept(), {"sessions": {}, "places": {}}, "no file")
        entry = self.b.register(SID, "tmux", "%7", "my-story", pid=os.getpid())
        self.assertEqual(entry, {"backend": "tmux", "place": "%7", "story": "my-story", "adhoc": False, "pid": os.getpid(),
                                 "at": entry["at"]})
        self.assertAlmostEqual(entry["at"], time.time(), delta=5)
        self.assertEqual((self.b.registered("tmux", "%7"), self.b.registered("tmux", "%8"), self.b.registered("background", "%7")),
                         (entry, None, None))
        self.b.note(SID, rung=1700000000)
        again = self.b.register(SID, "tmux", "%9", "my-story", pid=os.getpid())
        self.assertEqual((again["place"], again["rung"]), ("%9", 1700000000), "a resume in another pane keeps what was noted")
        self.b.note("never-registered", rung=1700000300)
        self.assertEqual(self.sessions()["never-registered"]["rung"], 1700000300)
        self.b.keep(lambda doc: doc["places"].update({"tmux %3": {"parked": 1700000000}}))
        self.assertEqual(json.loads(self.b.STATE.read_text())["places"], {"tmux %3": {"parked": 1700000000}})
        self.assertEqual(sorted(p.name for p in self.b.STATE.parent.iterdir()), ["sessions.json", "sessions.lock"])

    def test_a_file_that_says_nothing_reads_as_empty(self):
        self.b.STATE.parent.mkdir(parents=True)
        for content in ("", "{", "[1]", '{"sessions": [], "places": {"tmux %1": 5}}'):
            self.b.STATE.write_text(content)
            self.assertEqual(self.b.kept(), {"sessions": {}, "places": {}}, content)
        self.assertEqual(self.b.Backend().story("%1"), "")

    def test_a_session_that_is_gone_leaves_its_place_then_the_file(self):
        now, gone = time.time(), self.gone()
        self.b.register("was-here", "tmux", "%7", "st", pid=gone)
        self.b.register("is-here", "tmux", "%7", "other", pid=os.getpid())
        self.assertEqual((list(self.sessions()), self.b.TMUX.story("%7")), (["is-here"], "other"))
        self.assertIsNone(self.b.register("run-from-inside-it", "tmux", "%7", "other", pid=gone, inside=[1, os.getpid()]),
                          "the pane is the session's that started this one: nothing is taken from it")
        self.b.register("cleared", "tmux", "%7", "other", pid=os.getpid())
        self.assertEqual(list(self.sessions()), ["cleared"], "a new id in the same process")
        self.b.register("is-here", "tmux", "%7", "other", pid=os.getpid())
        self.b.keep(lambda doc: doc["sessions"].update({
            "ended-long-ago": {"backend": "tmux", "place": "%1", "pid": gone, "at": now - 2 * self.b.GONE},
            "ended-today": {"backend": "tmux", "place": "%2", "pid": gone, "at": now - 3600},
            "still-running": {"backend": "tmux", "place": "%3", "pid": os.getpid(), "at": now - 2 * self.b.GONE},
            "noted-long-ago": {"rung": 5, "at": now - 2 * self.b.GONE}}))
        self.b.register("next", "tmux", "%4")
        self.assertEqual(sorted(self.sessions()), ["ended-today", "is-here", "next", "still-running"])

    def transcript(self, sid):
        """What Claude Code keeps of a session, which `claude --resume <id>` takes it up from."""
        path = self.b.STATE.parent.parent / "projects" / "-Users-me-repo" / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}\n")
        return path

    def test_a_session_with_a_role_finds_its_entry_after_a_restart(self):
        now, gone = int(time.time()), self.gone()
        for sid in ("coord", "taken", "plain", "coord-here"):
            self.transcript(sid)
        long_ago = {"backend": "tmux", "pid": gone, "at": now - 2 * self.b.GONE}
        self.b.keep(lambda doc: doc["sessions"].update({
            "coord": {**long_ago, "place": "%1", "story": "", "workspace": "studio", "role": "coordinator"},
            "taken": {**long_ago, "place": "%2", "workspace": "studio", "role": ""},
            "plain": {**long_ago, "place": "%3", "workspace": "studio"},
            "no-transcript": {**long_ago, "place": "%4", "role": "coordinator"},
            "coord-here": {**long_ago, "place": "%7", "at": now - 60, "workspace": "notes", "role": "coordinator"}}))
        self.b.register("first", "tmux", "%7", pid=os.getpid())  # every process went: a restart, and pane ids begin again
        kept = self.sessions()
        self.assertEqual(sorted(kept), ["coord", "coord-here", "first", "taken"])
        self.transcript("pid-reused")
        self.b.keep(lambda doc: doc["sessions"].update({"pid-reused": {**long_ago, "pid": os.getppid(), "place": "%8", "role": "coordinator"}}))
        self.b.register("second", "tmux", "%8", pid=os.getpid())
        self.assertEqual(self.sessions().pop("pid-reused"), {"at": now - 2 * self.b.GONE, "role": "coordinator"},
                         "its pid is a live process's, which after a restart is another's: its place is taken, so it left")
        self.b.keep(lambda doc: [doc["sessions"].pop(sid) for sid in ("pid-reused", "second")])
        self.assertEqual((kept["coord"], kept["coord-here"]),
                         ({"at": now - 2 * self.b.GONE, "story": "", "workspace": "studio", "role": "coordinator"},
                          {"at": now - 60, "workspace": "notes", "role": "coordinator"}),
                         "it runs nowhere until its session comes back: its pane and its pid may be another's by now")
        self.assertEqual(self.b.registered("tmux", "%7")["pid"], os.getpid())
        back = self.b.register("coord", "tmux", "%5", pid=os.getppid(), workspace="mobile")  # claude --resume, from a folder mobile lists
        self.assertEqual({k: back.get(k) for k in ("backend", "place", "pid", "workspace", "role")},
                         {"backend": "tmux", "place": "%5", "pid": os.getppid(), "workspace": "studio", "role": "coordinator"})
        self.transcript("taken").unlink()
        self.b.register("next", "tmux", "%6")
        self.assertEqual(sorted(self.sessions()), ["coord", "coord-here", "first", "next"], "it cannot come back: it goes")

    def test_a_workspace_has_one_coordinator_and_one_that_ended_comes_back_as_none(self):
        gone, now = self.gone(), int(time.time())
        self.transcript("old")
        self.b.keep(lambda doc: doc["sessions"].update({
            "old": {"backend": "tmux", "place": "%1", "pid": gone, "at": now, "workspace": "studio", "role": "coordinator"},
            "mobile-old": {"backend": "tmux", "place": "%2", "pid": gone, "at": now, "workspace": "mobile", "role": "coordinator"},
            "live": {"backend": "tmux", "place": "%3", "pid": os.getppid(), "at": now, "workspace": "studio", "role": "coordinator"}}))
        self.b.register("new", "tmux", "%4", pid=os.getpid(), workspace="studio", role="coordinator")
        self.assertEqual({sid: entry.get("role") for sid, entry in self.sessions().items()},
                         {"old": "", "mobile-old": "coordinator", "live": "coordinator", "new": "coordinator"},
                         "the one that ended, in that workspace alone; a live one is the launches' to refuse")
        self.assertEqual(self.b.register("old", "tmux", "%5", pid=1)["role"], "", "resumed: a session like any other")

    def test_coordinators_that_ran_side_by_side_all_come_back_after_a_restart(self):
        """flowkit-launch coord refuses no second coordinator, so a workspace can hold several. After a
        restart every process went: the first one resumed only registers again, and takes nothing.
        In `default` nothing is taken at all: the coordinators started by hand run there side by side."""
        ended = {"backend": "tmux", "pid": self.gone(), "at": int(time.time()) - 2 * self.b.GONE, "role": "coordinator"}
        for sid in "abcd":
            self.transcript(sid)
        self.b.keep(lambda doc: doc["sessions"].update({
            "a": {**ended, "place": "%1", "workspace": "studio"}, "b": {**ended, "place": "%2", "workspace": "studio"},
            "c": {**ended, "place": "%3"}, "d": {**ended, "place": "%4"}}))
        roles = lambda: "".join(sid for sid, entry in sorted(self.sessions().items()) if entry["role"] == "coordinator")
        self.b.register("a", "tmux", "%1", pid=os.getpid())  # a terminal's restore: claude --resume, no words of a start
        self.assertEqual(roles(), "abcd", "it was studio's coordinator before: it becomes nothing")
        self.b.register("e", "tmux", "%1", pid=os.getpid())  # the same process after /clear, under another id
        self.assertEqual(roles(), "bcde")
        self.b.register("c", "tmux", "%3", pid=os.getppid())
        self.b.register("f", "tmux", "%5", pid=os.getppid(), role="coordinator")  # started in default while d is stopped
        self.assertEqual(roles(), "bcdef", "default holds several")
        self.b.register("g", "tmux", "%6", pid=os.getppid(), workspace="studio", role="coordinator")
        self.assertEqual(roles(), "cdefg", "one that becomes studio's coordinator takes it from b, which ended")

    def test_an_entry_says_a_login_only_when_the_session_told_it(self):
        """`config` comes from the session's own start: one registered from outside it, as a background session
        is, says nothing of its login, so capacity.py claims nothing of it (logins_of())."""
        self.assertNotIn("config", self.b.register("bg-1", "background", "bg-1", pid=os.getpid()))
        told = self.b.register(SID, "tmux", "%7", pid=os.getpid(), config="/Users/me/.claude-b")
        self.assertEqual(told["config"], "/Users/me/.claude-b", "as its own start spelled it")
        self.assertEqual(self.b.register(SID, "tmux", "%7", pid=os.getpid())["config"], "/Users/me/.claude-b",
                         "registered again from outside it: what it said itself stays")
        self.assertIsNone(self.b.register(SID, "tmux", "%7", pid=os.getpid(), config=None)["config"], "no variable: the default login")

    def test_a_session_flowkit_started_is_marked_so_for_as_long_as_that_process_has_it(self):
        """`launched`: taking flowkit out ends these sessions alone (setup_call.py). `born` is no such mark: a restart of
        flowkit's gives it to a session started by hand, and a /clear takes it away."""
        me, other, mark = os.getpid(), os.getppid(), lambda entry: entry.get("launched")
        self.b.launched("tmux", "%7", "st", name="st-s2")
        self.assertIs(mark(self.b.register(SID, "tmux", "%7", pid=me)), True)
        self.assertIs(mark(self.b.register(SID, "tmux", "%7", pid=me)), True, "a compaction")
        self.assertIs(mark(self.b.register("cleared", "tmux", "%7", pid=me)), True, "a /clear: the same process")
        self.b.launched("tmux", "%7", "st", name="st-s2", restart="cleared")
        self.assertIs(mark(self.b.register("cleared", "tmux", "%7", pid=other)), True, "flowkit restarted what it had started")
        self.assertNotIn("launched", self.b.register("cleared", "tmux", "%9", pid=me), "taken up again by hand, in another process")
        self.b.launched("tmux", "%9", "st", name="st-s2", restart="cleared")
        self.assertNotIn("launched", self.b.register("cleared", "tmux", "%9", pid=other), "a restart makes it none of flowkit's")
        self.assertNotIn("launched", self.b.register("by-hand", "tmux", "%1", pid=me))
        self.b.note("ended", launched=True, pid=self.gone())
        self.assertNotIn("launched", self.b.register("ended", "tmux", "%1", pid=me), "a /resume in a session started by hand")
        self.b.launched("tmux", "%2", "st", name="st-s3")
        self.b.register("s-3", "tmux", "%2", pid=me)
        self.b.note("ended", pid=self.gone())
        self.assertIs(mark(self.b.register("ended", "tmux", "%2", pid=me)), True, "a /resume in one flowkit started: its process still")

    def test_a_thread_registers_under_remote_at_its_own_id_and_takes_no_one_s_place(self):
        self.b.register("in-the-pane", "tmux", "%7", "st", pid=os.getpid())
        entry = self.b.register("thread-1", "remote", "thread-1", pid=os.getpid(), workspace="notes")
        self.assertEqual(entry, {"backend": "remote", "place": "thread-1", "story": "", "adhoc": False, "pid": os.getpid(),
                                 "at": entry["at"], "workspace": "notes"})
        self.b.register("thread-2", "remote", "thread-2", pid=os.getpid())
        self.assertEqual(sorted(self.sessions()), ["in-the-pane", "thread-1", "thread-2"], "two threads of one bridge, and its pane's own")
        self.assertEqual((self.b.registered("remote", "thread-1"), self.b.registered("tmux", "thread-1")), (entry, None))
        self.assertEqual(self.b.REMOTE.story(self.b.Place("thread-1", False, None)), "", "its story comes with its first close")
        self.assertEqual([p for p in self.b.TMUX.places()], [], "a reader that goes by backend and place meets no pane in it")

    def test_a_link_is_what_the_session_s_file_says_in_the_form_a_launch_reads_from_the_screen(self):
        self.assertEqual(self.b.link({"bridgeSessionId": "session_01AbCdEf"}), "https://claude.ai/code/session_01AbCdEf")
        self.assertEqual(self.b.LINK.search("at https://claude.ai/code/session_01AbCdEf now").group(0),
                         self.b.link({"bridgeSessionId": "session_01AbCdEf"}))
        for info in ({}, {"bridgeSessionId": None}, {"bridgeSessionId": ""}, {"bridgeSessionId": "session_01 x"},
                     {"bridgeSessionId": "cse_01AbCdEf"}):
            self.assertIsNone(self.b.link(info), info)

    def test_two_writers_at_once_lose_nothing(self):
        code = ("import importlib.util as u, sys\nfrom pathlib import Path\n"
                "s = u.spec_from_file_location('b', sys.argv[1]); b = u.module_from_spec(s); s.loader.exec_module(b)\n"
                "b.STATE = Path(sys.argv[2])\n"
                "for i in range(25):\n    b.note(f'{sys.argv[3]}-{i}', n=i)\n")
        writers = [subprocess.Popen([sys.executable, "-c", code, str(BACKEND), str(self.b.STATE), str(n)]) for n in range(4)]
        self.assertEqual([w.wait() for w in writers], [0] * 4)
        self.assertEqual(len(self.sessions()), 100)


class Launching(Case):
    """Where a launch goes and what it writes before its session runs: what the place was opened
    for and when, taken over by the session as it registers."""

    def setUp(self):
        super().setUp()
        self.t, self.g = self.b.TMUX, self.b.BACKGROUND
        self.repo = self.tmp / "repo"
        self.repo.mkdir()

    def asked(self, **more):
        return self.b.Launch(**{"story": "st", "name": "st-s2", "cwd": "/r", "args": "--name 'st-s2'", "target": "srv/main", **more})

    def record(self, pane="%7"):
        return self.b.kept()["places"].get(f"tmux {pane}")

    def panes(self, *rows):
        (self.tmp / "panes").write_text("".join(SEP.join(row) + "\n" for row in rows))

    def test_the_target_is_the_server_and_session_this_runs_in_or_the_one_a_caller_names(self):
        self.assertEqual(self.g.target(), "", "the background needs none")
        with self.assertRaises(self.b.Refused) as outside:
            self.t.target()
        self.assertEqual((outside.exception.why, str(outside.exception)), ("outside", "not inside tmux"))
        (self.tmp / "story").write_text("work\n")
        with mock.patch.dict(os.environ, {"TMUX": "/tmp/tmux-1/default,1,0", "TMUX_PANE": "%7"}):
            self.assertEqual(self.t.target(), "default/work")
            self.assertEqual(self.calls(), ["tmux display-message -p -t %7 #{session_name}"])
            with mock.patch.dict(os.environ, {"FLOWKIT_TARGET": "srv/main"}):
                self.assertEqual((self.t.target(), self.calls()), ("srv/main", []), "kept by a queued launch or a watch")
                self.assertIsNone(self.t.here(), "a pane of another server is not here: pane ids repeat")
                self.t.escape("%3")
                self.assertEqual(self.calls(), ["tmux -L srv send-keys -t %3 Escape"])
                with mock.patch.dict(os.environ, {"FLOWKIT_TMUX_SOCKET": "old", "FLOWKIT_TMUX_SESSION": "one"}):
                    self.assertEqual(self.t.target(), "old/one", "tmux's own names, as a launch of 0.15.0 was queued with")
        with mock.patch.dict(os.environ, {"FLOWKIT_TMUX_SOCKET": "srv"}), self.assertRaises(self.b.Refused) as nowhere:
            self.t.target()
        self.assertEqual((nowhere.exception.why, str(nowhere.exception)), ("nowhere", "no tmux session to launch in on server 'srv'"))

    def test_the_plan_is_an_idle_shell_a_free_slot_or_a_new_tab_of_the_story(self):
        tabs = "#{@flowkit_story_part} #{window_id} #{window_panes} #{@flowkit_story}"
        plan = self.t.plan(self.asked(reporter="st-report"), [])
        self.assertEqual((plan.tab, plan.pane, plan.part, plan.reporter), ("st", "new", 1, "in slot 1"))
        self.assertEqual(self.calls()[0], f"tmux list-windows -t =main: -F {tabs}", "the session of exactly that name")
        self.assertEqual(plan.show(self.asked()), [("tab", "new tab st after the last one"), ("pane", "<new, tiled after the last pane>"),
                                                   ("send", "cd '/r' && clear; claude --name 'st-s2'")])
        (self.tmp / "windows").write_text("2 @4 3 st\n1 @3 9 st\n1 @9 1 other\n @1 1\n")
        (self.tmp / "panes").write_text("%4 2.1.328 0 0\n%5 zsh 0 1\n%6 zsh 0 0\n")
        plan = self.t.plan(self.asked(reporter="st-report"), [{"name": "st-report"}])
        self.assertEqual((plan.tab, plan.pane, plan.win, plan.reporter), ("", "%6", "@3", ""), "the first idle shell, by part")
        (self.tmp / "panes").write_text("%4 2.1.328 0 0\n")
        plan = self.t.plan(self.asked(), [])
        self.assertEqual((plan.pane, plan.win), ("new", "@4"), "part 1 is full: a slot in part 2")
        (self.tmp / "windows").write_text("2 @4 9 st\n1 @3 9 st\n")
        plan = self.t.plan(self.asked(), [])
        self.assertEqual((plan.tab, plan.pane, plan.part), ("st-3", "new", 3))
        (self.tmp / "story").write_text("vim\n")
        with self.assertRaises(self.b.Refused) as busy:
            self.t.plan(self.asked(place="%9"), [])
        self.assertEqual((busy.exception.why, str(busy.exception)), ("busy", "pane %9 is running 'vim', not an idle shell"))

    def test_a_missing_session_is_made_only_on_a_server_that_has_settled(self):
        """The session a target names is asked for by its exact name. One that is not there is made
        with the story's tab as its window, but only when the server started two minutes ago or
        longer, or says its restore is over; before that, and with no server, the launch waits."""
        self.assertEqual((self.b.only("my.proj"), self.b.within("stud"), self.b.within("stud", "{end}")),
                         ("=my.proj:", "=stud:", "=stud:{end}"), "with the colon: tmux reads a bare `=my.proj` as a window and a pane")
        launch = self.asked()
        self.assertEqual((self.t.absent("srv/main"), self.calls()),
                         (("", ""), ["tmux has-session -t =main:", "tmux show-options -qv -t =main: @flowkit_first"]))
        self.assertEqual((self.g.absent(""), self.t.beside("srv/main"), self.g.beside("")), (("", ""), "srv/", ""))
        self.assertFalse(self.t.plan(launch, []).make)
        (self.tmp / "first").write_text("1\n")  # the session a server that flowkit started itself began with
        (self.tmp / "story").write_text(f"{int(time.time()) - 5}\n")
        self.assertEqual(self.t.absent("srv/main"), ("restore", "tmux server 'srv' started under 2 minutes ago and may still be "
                                                     "restoring its sessions: a launch goes into session 'main' once it has settled"))
        (self.tmp / "marker").write_text("1796000000\n")
        self.assertEqual(self.t.absent("srv/main"), ("", ""), "nothing restores into a server that says so")
        for name in ("first", "story", "marker"):
            (self.tmp / name).write_text("")
        (self.tmp / "nosession").write_text("")
        plan = self.t.plan(launch, [])
        self.assertEqual((plan.make, plan.tab, plan.show(launch)[0]), (True, "st", ("tab", "new tab st in a new tmux session main")))
        (self.tmp / "story").write_text(f"{int(time.time()) - 5}\n")
        self.calls()
        self.assertEqual(self.t.absent("srv/main"), ("restore", "tmux server 'srv' started under 2 minutes ago and may still be "
                                                     "restoring its sessions: session 'main' is made once it has settled"))
        self.assertEqual(self.calls(), ["tmux has-session -t =main:", "tmux display-message -p #{start_time}",
                                        "tmux show-options -gqv @flowkit_restored"])
        with self.assertRaises(self.b.Refused) as early:
            self.t.make(plan, launch)
        self.assertEqual((early.exception.why, [c for c in self.calls() if "new-session" in c]), ("restore", []))
        (self.tmp / "marker").write_text("1796000000\n")
        self.assertEqual(self.t.absent("srv/main"), ("session", ""), "the restore said it is over")
        (self.tmp / "marker").write_text("")
        (self.tmp / "story").write_text(f"{int(time.time()) - self.b.SETTLING}\n")
        self.assertEqual(self.t.absent("srv/main"), ("session", ""), "a server two minutes old has settled")
        (self.tmp / "refuse").write_text("")
        with self.assertRaises(self.b.Refused) as failed:
            self.t.make(plan, launch)
        self.assertEqual(failed.exception.why, "failed")
        (self.tmp / "refuse").unlink()
        self.calls()
        self.assertEqual(self.t.make(plan, launch), "@9", "the story's tab is the new session's window")
        self.assertEqual(self.calls()[-1], "tmux -N new-session -d -s main -n st -c /r -P -F #{window_id}")
        self.assertEqual(self.t.make(plan, launch), "", "there by now: the tab is a new window of it")
        (self.tmp / "noserver").write_text("")
        (self.tmp / "nosession").write_text("")
        self.assertEqual(self.t.absent("srv/main"), ("server", "no tmux server 'srv' runs: start tmux, and the launch goes to "
                                                    "its session 'main'"))
        with self.assertRaises(self.b.Refused) as none:
            self.t.make(plan, launch)
        self.assertEqual((none.exception.why, self.b.WAITS), ("server", ("restore", "server")))

    def test_a_session_of_that_name_runs_where_claude_lists_it_or_a_pane_shows_it(self):
        row = ["900", "%1", "work", "@1", "1", "w", "1", "2.1.328", "", "", "", "", "", "", "✳ st-s2"]
        self.panes(row, [*row[:1], "%2", *row[2:7], "zsh", *row[8:14], "st-s3"])
        self.assertEqual(self.b.running(self.t, "st-s2", [{"name": "st-s2"}]), "claude agents")
        self.assertEqual(self.b.running(self.t, "st-s2", []), "%1", "not listed yet: its pane's title")
        self.assertEqual(self.b.running(self.t, "st-s3", []), "", "a shell that kept a title runs nothing")
        with mock.patch.dict(os.environ, {"TMUX_PANE": "%1"}):
            self.assertEqual(self.b.running(self.t, "st-s2", []), "", "never the pane this runs in")
        self.assertEqual(self.b.running(self.g, "st-s2", []), "")

    def test_a_launch_writes_what_the_pane_was_opened_for_before_it_types(self):
        token = self.t.typed("%7", "st-s2", "--name 'st-s2'", self.asked())
        record = self.record()
        self.assertEqual((record["story"], record["adhoc"], record["name"], record["by"]), ("st", False, "st-s2", os.getpid()))
        self.assertAlmostEqual(record["born"], time.time(), delta=5)
        self.assertEqual((token.parent, token.read_text()), (self.b.STATE.parent / "typed", ""), "the line's token, there until it runs")
        self.assertEqual(self.calls()[-2:], [
            "tmux send-keys -t %7 C-u",
            f"tmux send-keys -t %7 cd '/r' && clear; command rm -- '{token}' 2>/dev/null && claude --name 'st-s2' Enter"])
        self.assertEqual((self.t.story("%7"), self.calls()), ("st", []), "the file answers, tmux is not asked")
        self.b.keep(lambda doc: doc["places"]["tmux %7"].update(parked=5))
        old = time.time() - 2 * 86400
        os.utime(token, (old, old))
        again = self.t.typed("%7", "look", "--name 'look'", self.asked(story="adhoc", adhoc=True))
        self.assertEqual({k: v for k, v in self.record().items() if k != "born"},
                         {"story": "", "adhoc": True, "name": "look", "by": os.getpid()},
                         "a one-off has no story, and the dialog seen for the pane's last session is not this one's")
        self.assertEqual(list(token.parent.iterdir()), [again], "a token a day old is of a line that never ran")

    def folders(self):
        """Every pair of config folders a launch and the pane's shell can have, and what the line then opens on:
        (this process's CLAUDE_CONFIG_DIR, None for unset; the pane's, "" for none; what stands before `claude`)."""
        home = self.tmp / "home"
        (home / ".claude").mkdir(parents=True)
        (home / "linked").symlink_to(home / ".claude")
        work, spaced, own = f"{home}/.claude-work", f"{home}/it's work", f"{home}/.claude"
        named, off = "CLAUDE_CONFIG_DIR=", "env -u CLAUDE_CONFIG_DIR "
        return home, ((work, "", f"{named}{work} "), (work, f"{home}/other", f"{named}{work} "), (work + "/", "", f"{named}{work}/ "),
                      ("~/.claude-work", "", f"{named}'~/.claude-work' "), (spaced, "", f"{named}{shlex.quote(spaced)} "),
                      (None, "", ""), ("", "", ""), (None, own, ""), (own, "", ""), (own + "/", "", ""), (f"{home}/linked", "", ""),
                      (own, own, ""), (None, work, off), (own, work, off))

    def on(self, home, folder):
        """This process as a session that runs on that config folder, None for the default one, has it."""
        return mock.patch.dict(os.environ, {"HOME": str(home), **({} if folder is None else {"CLAUDE_CONFIG_DIR": folder})})

    def test_a_line_names_the_config_folder_it_was_launched_from(self):
        """Two accounts in two folders: a pane's shell has the tmux server's environment, never the launching session's. The
        folder is spelled as it is there, since Claude Code keeps a login under the spelling. ~/.claude is never named: two
        logins may share it, and a wrapper of the user's says which of them a session gets."""
        home, cases = self.folders()
        for mine, panes, first in cases:
            (self.tmp / "folder").write_text(f"{panes}\n")
            with self.subTest(mine=mine, panes=panes), self.on(home, mine):
                token = self.t.typed("%7", "st-s2", "--name 'st-s2'", self.asked())
                self.assertEqual(self.calls()[-1], f"tmux send-keys -t %7 cd '/r' && clear; command rm -- '{token}' 2>/dev/null && "
                                                   f"{first}claude --name 'st-s2' Enter")
                self.assertEqual(self.t.plan(self.asked(), []).show(self.asked())[-1],
                                 ("send", f"cd '/r' && clear; {first}claude --name 'st-s2'"), "a dry run says the same")
                self.t.typed("%7", "st-s2", "resumed '/j'", self.asked(program="python3 handoff.py", restart=SID))
                self.assertIn("&& python3 handoff.py resumed '/j' Enter", self.calls()[-1], "a restart brings the login of its own")

    def test_a_reporter_starts_on_the_same_folder_as_its_story_s_session(self):
        home, cases = self.folders()
        asked = self.asked(reporter="st-report", reporter_args="--name 'st-report'", rc=False)
        with self.on(home, cases[0][0]), mock.patch.object(self.b.Tmux, "start", lambda *a: None):
            plan = self.t.plan(asked, [])
            (self.tmp / "panes").write_text("%7\n")
            list(self.t.open(asked, plan))
        typed = [call.rpartition(" && ")[2] for call in self.calls() if call.endswith(" Enter")]
        self.assertEqual(typed, [f"{cases[0][2]}claude --name 'st-report' Enter", f"{cases[0][2]}claude --name 'st-s2' Enter"])

    def claim(self, pane, name, by, age=0):
        """A place's record as another launch (pid `by`) wrote it `age` seconds ago."""
        self.b.keep(lambda doc: doc["places"].update({f"tmux {pane}": {
            "story": "st", "adhoc": False, "born": int(time.time()) - age, "name": name, "by": by}}))
        return self.record(pane)

    def test_a_claim_holds_while_its_launcher_runs_and_some_minutes_from_when_it_was_made(self):
        gone = subprocess.Popen(["true"])
        gone.wait()
        runs = os.getppid()
        for by, age, holds in ((gone.pid, 0, True), (gone.pid, self.b.CLAIMED + 1, False), (runs, self.b.CLAIMED + 1, True),
                               (runs, 10 * self.b.CLAIMED + 1, False)):
            self.assertEqual(self.b.claimed(self.claim("%7", "st-s2", by, age)), holds, (by, age))
        mine = self.claim("%7", "st-s2", os.getpid())
        self.assertEqual((self.b.claimed(mine), self.b.claimed(mine, False)), (False, True), "a launch's own claim is not in its way")
        self.assertFalse(self.b.claimed({"story": "st", "born": int(time.time())}), "what a release before 0.19.0 wrote claims nothing")

    def test_a_place_another_launch_claimed_is_not_taken_twice(self):
        theirs = self.claim("%7", "st-s3", os.getppid())
        self.assertFalse(self.b.launched("tmux", "%7", "other", name="other-s1"), "compared and set: the first claim stays")
        self.assertEqual(self.record(), theirs)
        self.b.released("tmux", "%7")
        self.assertEqual(self.record(), theirs, "only its own launch gives it back")
        self.assertTrue(self.b.launched("tmux", "%8", "other", name="other-s1"))
        self.assertTrue(self.b.launched("tmux", "%8", "other", name="other-s1"), "its own again, at each typing")
        self.b.released("tmux", "%8")
        self.assertIsNone(self.record("%8"))
        self.claim("%7", "st-s3", os.getppid(), 10 * self.b.CLAIMED + 1)
        self.assertTrue(self.b.launched("tmux", "%7", "other", name="other-s1"), "a claim that holds no more is in nobody's way")

    def test_a_claimed_pane_is_no_idle_shell_and_its_session_counts_as_running(self):
        self.claim("%6", "st-report", os.getppid())
        self.assertEqual((self.b.launching("st-report"), self.b.launching("st-s2")), ("%6", ""))
        self.assertEqual(self.b.running(self.t, "st-report", []), "being launched in %6", "the namesake check counts claims")
        (self.tmp / "windows").write_text("1 @3 3 st\n")
        (self.tmp / "panes").write_text("%6 zsh 0 0\n%8 zsh 0 0\n")
        plan = self.t.plan(self.asked(reporter="st-report"), [])
        self.assertEqual((plan.pane, plan.win, plan.reporter), ("%8", "@3", ""), "the next idle shell, and no second reporter")
        (self.tmp / "panes").write_text("%6 zsh 0 0\n")
        self.assertEqual(self.t.plan(self.asked(), []).pane, "new", "a slot of its own")
        (self.tmp / "story").write_text("zsh\n")
        with self.assertRaises(self.b.Refused) as busy:
            self.t.plan(self.asked(place="%6"), [])
        self.assertEqual((busy.exception.why, str(busy.exception)),
                         ("busy", "pane %6 is another launch's: its session is starting there"))
        self.assertEqual(self.g.plan(self.asked(reporter="st-report"), []).reporter, "", "in the background too")

    def test_a_pane_claimed_between_the_plan_and_the_typing_is_refused_as_busy(self):
        (self.tmp / "windows").write_text("1 @3 3 st\n")
        (self.tmp / "panes").write_text("%6 zsh 0 0\n")
        plan = self.t.plan(self.asked(), [])
        self.assertEqual(plan.pane, "%6")
        self.claim("%6", "other-s1", os.getppid())
        self.calls()
        with self.assertRaises(self.b.Refused) as busy:
            list(self.t.open(self.asked(), plan))
        self.assertEqual(busy.exception.why, "busy")
        self.assertEqual([c for c in self.calls() if "send-keys" in c], [], "nothing is typed into it")

    def test_a_session_that_is_restarted_gets_no_line_while_the_one_that_restarts_it_runs(self):
        """Its claim stands from before its process ends until it is back: every line but a program's own (LINE) is `busy`."""
        (self.tmp / "screen").write_text("\u276f\u00a0\n")
        pane, runs = self.b.Place("%7", False, None), os.getppid()
        gone = subprocess.Popen(["true"])
        gone.wait()
        hows = (self.b.FREE, self.b.COMMAND, self.b.OVER, self.b.ESCAPE)
        typed = lambda: [self.t.type(pane, "a line", how) for how in hows]
        for by, age, restart, why in ((runs, 0, SID, "busy"), (runs, self.b.CLAIMED + 1, SID, "busy"), (gone.pid, 0, SID, ""),
                                      (os.getpid(), 0, SID, ""), (runs, 0, "", ""), (runs, 10 * self.b.CLAIMED + 1, SID, "")):
            self.claim("%7", "st-s2", by, age)
            self.b.keep(lambda doc: doc["places"]["tmux %7"].update(restart=restart))
            self.calls()
            self.assertEqual((self.t.parked(pane), self.t.parked("%7"), typed()), (why, why, [why] * 4), (by, age, restart))
            if why:
                self.assertEqual(self.calls(), [], "nothing is asked, no Escape pressed")
            self.assertEqual(self.t.type(pane, "a line"), "")
        self.assertEqual(self.t.parked("%8"), "", "another pane")

    def test_a_restart_s_claim_is_its_own_s_and_takes_over_one_of_a_process_that_is_gone(self):
        gone = subprocess.Popen(["true"])
        gone.wait()
        mine = lambda restart=SID: self.b.launched("tmux", "%7", "st", name="st-s2", workspace="app", role="coordinator", restart=restart)
        for by, of, won in ((os.getppid(), SID, False), (gone.pid, SID, True), (gone.pid, "another", False), (gone.pid, "", False)):
            theirs = self.claim("%7", "st-s2", by)
            self.b.keep(lambda doc: doc["places"]["tmux %7"].update(restart=of))
            self.assertEqual(mine(), won, (by, of))
            if won:
                self.assertEqual({k: v for k, v in self.record().items() if k != "born"}, {
                    "story": "st", "adhoc": False, "workspace": "app", "role": "coordinator", "name": "st-s2", "by": os.getpid(), "restart": SID})
            else:
                self.assertEqual(self.record()["by"], theirs["by"])
        self.claim("%7", "st-s2", gone.pid)
        self.b.keep(lambda doc: doc["places"]["tmux %7"].update(restart=SID))
        self.assertFalse(self.b.launched("tmux", "%7", "st", name="st-s3"), "a launch waits as for any claim")
        self.b.keep(lambda doc: doc["places"].clear())
        self.t.typed("%7", "st-s2", "resumed '/j'", self.asked(restart=SID))
        self.assertEqual(self.record()["restart"], SID, "the line typed keeps the claim a restart's")
        entry = self.b.register(SID, "tmux", "%7", "its tab's", pid=os.getpid())
        self.assertEqual((entry["story"], self.record()), ("st", None), "back: anyone types again")

    def test_a_session_taken_up_after_a_reboot_is_flowkits_again_though_its_entry_went_and_nobody_else_in_its_pane_is(self):
        for ours, sid, entry, story, launched in ((True, SID, {}, "st", True), (False, SID, {}, "st", None), (True, "another", {}, "its tab's", None),
                                                  (False, SID, {"launched": True, "pid": 1}, "st", True)):
            self.b.keep(lambda doc: (doc["places"].clear(), doc["sessions"].clear(), doc["sessions"].update({SID: entry} if entry else {})))
            self.t.typed("%7", "st-s2", "resumed '/j'", self.asked(restart=SID, ours=ours))
            got = self.b.register(sid, "tmux", "%7", "its tab's", pid=os.getpid())
            self.assertEqual((got["story"], got.get("launched"), self.record()), (story, launched, None), (ours, sid, entry))

    def test_a_restart_asks_what_runs_in_front_of_the_pane_and_leaves_copy_mode(self):
        (self.tmp / "story").write_text("4242\n")
        self.stub("ps", f'echo "ps $*" >> {self.tmp}/calls; cat {self.tmp}/ps\n')
        for ps, front in ((" 4242  4242\n", True), (" 4242  5151\n", False), ("", None)):
            (self.tmp / "ps").write_text(ps)
            self.assertIs(self.t.front("%7"), front, ps)
        self.assertEqual(self.calls()[:2], ["tmux display-message -p -t %7 #{pane_pid}", "ps -o pgid=,tpgid= -p 4242"])
        (self.tmp / "story").write_text("")
        self.assertEqual((self.t.front(self.b.Place("%7", False, None)), self.calls()), (None, ["tmux display-message -p -t %7 #{pane_pid}"]),
                         "a pane that is gone: ps is not asked")
        self.t.plain("%7")
        self.assertEqual(self.calls(), ["tmux copy-mode -q -t %7"])
        (self.tmp / "story").write_text("work\n")
        self.assertEqual((self.t.home("%7"), self.calls()), ("work", ["tmux display-message -p -t %7 #{session_name}"]))

    def test_a_tab_for_a_session_whose_pane_went_carries_no_story_s_mark(self):
        self.stub("tmux", f'echo "tmux $*" >> {self.tmp}/calls\ncase "$1" in\nhas-session) [ ! -f {self.tmp}/nosession ];;\n'
                          f"list-sessions) cat {self.tmp}/sessions;;\nnew-window) echo %12;;\nesac\n")
        self.assertEqual(self.t.tab("work", "s4", "/r"), "%12")
        self.assertEqual(self.calls(), ["tmux has-session -t =work:", "tmux new-window -d -a -t =work:{end} -n s4 -c /r -P -F #{pane_id}"])
        (self.tmp / "nosession").write_text("")
        (self.tmp / "sessions").write_text("main\nside\n")
        self.assertEqual((self.t.tab("work", "s4", "/r"), self.calls()[-1]), ("%12", "tmux new-window -d -a -t =main:{end} -n s4 -c /r -P -F #{pane_id}"))
        (self.tmp / "sessions").write_text("")
        with self.assertRaises(self.b.Refused) as none:
            self.t.tab("work", "s4", "/r")
        self.assertEqual((none.exception.why, str(none.exception)), ("nowhere", "no tmux session to open a tab in"))

    def test_the_story_s_lock_is_one_launcher_s_and_says_whose(self):
        held = self.b.locked("st")
        path = self.b.STATE.parent / "launch" / "st.lock"
        pid, at = path.read_text().split()
        self.assertEqual(int(pid), os.getpid())
        self.assertAlmostEqual(int(at), time.time(), delta=5)
        with mock.patch.dict(os.environ, {"FLOWKIT_LAUNCH_LOCK_WAIT": "0.3"}):
            started = time.time()
            self.assertIsNone(self.b.locked("st"), "held: nobody goes on without it")
            self.assertGreaterEqual(time.time() - started, 0.3)
            other = self.b.locked("other")
            self.assertIsNotNone(other, "another story's launches do not wait")
            self.b.unlock(other)
        self.b.unlock(held)
        self.assertEqual(path.read_text(), "", "nobody holds it")
        self.b.unlock(self.b.locked("st"))

    def test_the_session_takes_the_record_over_as_it_registers(self):
        self.b.launched("tmux", "%7", "st")
        born = self.record()["born"]
        entry = self.b.register(SID, "tmux", "%7", "what-its-tab-says", pid=os.getpid())
        self.assertEqual((entry["story"], entry["adhoc"], entry["born"]), ("st", False, born))
        self.assertIsNone(self.record(), "the record is the session's now")
        self.assertEqual(self.b.register(SID, "tmux", "%7", "st", pid=os.getpid())["born"], born, "a resume keeps its launch stamp")
        self.b.launched("tmux", "%8", "adhoc", True)
        entry = self.b.register("one-off", "tmux", "%8", "", pid=os.getpid())
        self.assertEqual((entry["story"], entry["adhoc"]), ("", True))

    def test_a_launch_whose_session_never_came_up_still_says_whose_pane_it_is(self):
        self.panes(["900", "%1", "work", "@1", "1", "w", "1", "zsh", "", "", "", "", "", "", "zsh"])
        self.b.launched("tmux", "%1", "st")
        pane = self.t.places()[0]
        self.assertEqual((pane["story"], pane["slug"], pane["title"]), ("st", "st", "zsh"), "its tab has no mark at all")
        self.assertAlmostEqual(int(pane["born"]), time.time(), delta=5)
        self.b.launched("tmux", "%1", "adhoc", True)
        pane = self.t.places()[0]
        self.assertEqual((pane["story"], pane["slug"]), ("adhoc", ""))

    def test_a_pane_used_again_is_the_new_launchs(self):
        self.panes(["900", "%7", "work", "@1", "1", "w", "1", "zsh", "old", "old", "", "100", "", "", ""])
        self.b.register("left", "tmux", "%7", "old", pid=os.getpid())
        self.b.keep(lambda doc: doc["sessions"]["left"].update(born=200))
        self.assertEqual(self.t.places()[0]["born"], "200", "the stamp its session took over")
        self.b.launched("tmux", "%7", "new")
        pane = self.t.places()[0]
        self.assertEqual((self.t.story("%7"), pane["story"], pane["slug"]), ("new", "new", "new"))
        self.assertEqual(int(pane["born"]), self.record()["born"])
        entry = self.b.register(SID, "tmux", "%7", "old", pid=os.getpid())
        self.assertEqual((entry["story"], list(self.b.kept()["sessions"])), ("new", [SID]), "the session that left is gone")

    def test_a_tab_an_older_launch_marked_is_read_from_tmux(self):
        row = ["900", "%1", "work", "@1", "1", "my-story", "2", "zsh", "my-story", "my-story", "", "1700000000", "", ""]
        self.panes(row)
        pane = self.t.places()[0]
        self.assertEqual((pane["story"], pane["slug"], pane["born"]), ("my-story", "my-story", "1700000000"))
        (self.tmp / "story").write_text(f"my-story{SEP}\n")
        self.assertEqual(self.t.story("%1"), "my-story")
        self.b.register(SID, "tmux", "%1", *self.t.marked("%1"), pid=os.getpid())
        self.assertEqual(self.b.kept()["sessions"][SID]["story"], "my-story", "a session starting there takes the tab's")

    def bg(self, said="backgrounded · abc123", code=0):
        d = self.tmp
        self.stub("claude", f'case "$1" in\nagents) cat {d}/agents.json;;\n'
                            f'--bg) echo "claude $* (in $(pwd -P))" >> {d}/calls; echo "{said}"; exit {code};;\n'
                            f'logs) echo "connect: https://claude.ai/code/session_AB12 (open)";;\nesac\nexit 0\n')

    def test_a_background_launch_writes_the_story_under_the_session_s_id(self):
        self.bg()
        self.agents([{"id": "abc123", "sessionId": SID, "pid": os.getpid(), "kind": "background", "name": "st-s2"}])
        asked, said = self.asked(cwd=str(self.repo), reporter="st-report"), []
        plan = self.g.plan(asked, [])
        self.assertEqual((plan.reporter, plan.show(asked)),
                         ("first", [("driver", "background"), ("run", f"cd '{self.repo}' && claude --bg --name 'st-s2'")]))
        asked.reporter_args = "--name 'st-report'"
        opened = list(self.g.open(asked, plan, said.append))
        link = "https://claude.ai/code/session_AB12"
        self.assertEqual([(o.name, o.where, o.up, o.rc, o.tried) for o in opened],
                         [("st-report", "driver=background id=abc123", True, link, 0),
                          ("st-s2", "driver=background id=abc123", True, link, 0)])
        self.assertEqual((said, self.calls()), ([], [f"claude --bg --name st-report (in {self.repo.resolve()})",
                                                     f"claude --bg --name st-s2 (in {self.repo.resolve()})"]))
        self.assertEqual(self.b.kept()["places"], {}, "listed: the id is no claim any more")
        entry = self.b.kept()["sessions"][SID]
        self.assertEqual((entry["backend"], entry["place"], entry["story"], entry["adhoc"]), ("background", SID, "st", False))
        self.assertEqual(self.g.story(self.b.Place(SID, False, None)), "st")
        self.agents([{"id": "abc123", "name": "st-report"}])
        self.assertEqual(self.g.plan(asked, []).reporter, "", "a stopped reporter is woken, not started again")

    def test_a_background_launch_runs_on_the_folder_of_its_launcher(self):
        """`claude --bg` is this process's child, and its background service is the folder's own: its line names nothing."""
        home = self.folders()[0]
        self.stub("claude", f'[ "$1" = --bg ] && echo "$3 on $CLAUDE_CONFIG_DIR" >> {self.tmp}/calls; echo "backgrounded · abc123"\n')
        for mine in (f"{home}/.claude-work", None):
            asked = self.asked(cwd=str(self.repo), reporter="st-report", reporter_args="--name 'st-report'", rc=False)
            with self.on(home, mine):
                list(self.g.open(asked, self.g.plan(asked, []), lambda line: None))
            self.assertEqual([call for call in self.calls() if " on " in call], [f"st-report on {mine or ''}", f"st-s2 on {mine or ''}"])

    def test_a_background_launch_that_is_not_listed_or_refused_says_so(self):
        self.bg()
        said = []
        asked, order = self.asked(cwd=str(self.repo), rc=False), []
        asked.unlock = lambda: order.append((self.calls(), list(self.slept)))
        (opened,) = self.g.open(asked, self.g.plan(self.asked(), []), said.append)
        self.assertEqual((opened.up, opened.rc, self.b.kept()["sessions"]), (False, "off", {}), "a printed id is a launch")
        self.assertEqual(order, [([f"claude --bg --name st-s2 (in {self.repo.resolve()})"], [])], "handed over, unlocked, then waited for")
        claim = self.b.kept()["places"]["background abc123"]
        self.assertEqual((claim["name"], claim["by"]), ("st-s2", os.getpid()), "until it is listed, the id is the launch's claim")
        self.assertEqual(said, ["warning: background session 'st-s2' (abc123) is not listed by claude agents after 15s; "
                                "check claude logs abc123"])
        for stub, why, text in ((("workspace not trusted", 1), "untrusted", "workspace not trusted"),
                                (("boom", 1), "start", "claude --bg failed:\nboom"),
                                (("started", 0), "start", "claude --bg printed no session id:\nstarted")):
            self.bg(*stub)
            with self.assertRaises(self.b.Refused) as refused:
                list(self.g.open(self.asked(cwd=str(self.repo)), self.g.plan(self.asked(), []), said.append))
            self.assertEqual((refused.exception.why, str(refused.exception)), (why, text))


class TakenOff(Case):
    """`remote_control` and `git_push` of handoff.conf: what a session flowkit starts goes without."""
    PUSH = {"permissions": {"deny": ["Bash(git push *)"]}}

    def setUp(self):
        super().setUp()
        self.b.CONF = self.tmp / "handoff.conf"
        self.PUSH = {"env": self.b.PUSH_OFF, **self.PUSH}

    def conf(self, *lines):
        self.b.CONF.write_text("".join(f"{line}\n" for line in lines))

    def test_only_on_and_no_line_are_on(self):
        self.assertEqual((self.b.off("git_push"), self.b.held({})), (False, {}), "no file: as without the lines")
        for line, off in (("git_push=on", False), ("git_push=", False), ("git_push = on ", False), ("# git_push=off", False), ("driver=tmux", False),
                          ("git_push=off", True), ("  git_push = off", True), ("git_push=no", True), ("git_push=On", True), ("git_push=ask", True),
                          ("git_push=on  # since Monday", True)):
            self.conf("reporter=on", line)
            self.assertEqual((self.b.off("git_push"), self.b.off("remote_control"), self.b.held({})), (off, False, self.PUSH if off else {}), line)
        self.b.CONF.write_bytes(b"\xef\xbb\xbfgit_push=off\n")
        self.assertTrue(self.b.off("git_push"), "saved with a byte-order mark before it")
        self.conf("git_push=off", "git_push=on")
        self.assertFalse(self.b.off("git_push"), "the last line counts, as for every key")
        self.b.CONF.unlink()
        self.b.CONF.mkdir()
        self.assertTrue(self.b.off("git_push") and self.b.off("remote_control"), "there and not readable: nothing is known to be on")

    def test_the_settings_of_a_start_have_what_the_lines_say_now(self):
        mine = {"env": {"A": "1"}, "permissions": {"allow": ["Bash(ls *)"], "deny": ["Bash(rm *)"]}, "worktree": {"bgIsolation": "none"}}
        given = lambda: json.loads(json.dumps(mine))
        for text in ({"env": {}, "permissions": {}}, {"permissions": {"deny": "no list"}}, mine):
            self.assertIs(self.b.held(text), text, "without a line not one key is touched")
        self.conf("git_push=off", "remote_control=off")
        off = self.b.held(given())
        self.assertEqual(off, {"env": {"A": "1", **self.b.PUSH_OFF}, "worktree": {"bgIsolation": "none"}, "remoteControlAtStartup": False,
                               "permissions": {"allow": ["Bash(ls *)"], "deny": ["Bash(rm *)", "Bash(git push *)"]}})
        self.assertEqual(self.b.held(off), off, "a second start adds nothing twice")
        self.conf("remote_control=off")
        self.assertEqual(self.b.held(off), {**mine, "remoteControlAtStartup": False}, "pushing is given back once its line is on")
        self.conf()
        self.assertEqual(self.b.held(off), {**mine, "remoteControlAtStartup": False}, "Remote Control is the user's to switch on again")
        self.assertEqual(self.b.held(self.PUSH), {})
        own = {"env": {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "a.b"}, "permissions": {"deny": ["Bash(git push *)"]}}
        self.assertEqual((self.b.held(own), self.b.held({"permissions": own["permissions"]})), (own, {"permissions": own["permissions"]}),
                         "a rule and git settings of the user's own stay")
        self.conf("remote_control=off")
        self.assertEqual(self.b.held(own), {**own, "remoteControlAtStartup": False}, "beside the other line too")
        self.conf("git_push=off")
        self.assertEqual(self.b.held(own)["permissions"], own["permissions"], "there once")

    def test_what_a_session_starts_does_not_get_its_marks(self):
        """A place's shell and Claude Code's background service keep the environment of whoever made them, so a session that may
        not push would hand that on, also after the line is on again."""
        self.stub("claude", f'echo "$1 ${{GIT_CONFIG_COUNT:-none}} ${{PROBE:-}}" >> {self.tmp}/calls; echo "backgrounded · abc123"\n')
        place = self.b.Place(SID, False, {"sessionId": SID, "id": "abc123", "cwd": str(self.tmp)})
        launch = self.b.Launch(story="st", name="st-s2", cwd=str(self.tmp))
        for given, passed in (({**self.b.PUSH_OFF, "PROBE": "p"}, "none"), ({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "a.b", "PROBE": "p"}, "1")):
            with mock.patch.dict(os.environ, given):
                self.b.BACKGROUND.hand("st-s2", "--name st-s2", launch)
                self.b.BACKGROUND.type(place, "a line")
                self.assertEqual(self.b.cleaned().get("GIT_CONFIG_COUNT", "none"), passed)
            self.assertEqual(self.calls(), [f"--bg {passed} p"] * 2)

    def test_the_lines_go_into_the_one_settings_flag_claude_reads(self):
        """Of two `--settings` Claude Code 2.1.358 reads the last alone."""
        own, off = {"env": {"A": "1"}}, self.b.compactly
        cases = (["--chrome", "a prompt"], ["--settings", '{"x":1}', "go"], ['--settings={"x":1}'], ["--settings", "mine.json"], ["--settings", "{broken"],
                 ["go", "--", "--settings", "mine.json"], ["--settings"])
        for args in cases:
            self.assertEqual(self.b.settled(args, own), (own, args), "no line: as it was")
        self.conf("git_push=off")
        both = off({"x": 1, "env": self.b.PUSH_OFF, "permissions": self.PUSH["permissions"]})
        mine = {"env": {"A": "1", **self.b.PUSH_OFF}, "permissions": self.PUSH["permissions"]}
        for args, given, left in ((cases[0], mine, cases[0]), (cases[1], own, ["--settings", both, "go"]), (cases[2], own, [f"--settings={both}"]),
                                  (["--settings", "old.json", *cases[1]], own, ["--settings", "old.json", "--settings", both, "go"]),
                                  (cases[5], mine, cases[5]), (cases[6], mine, cases[6])):
            self.assertEqual(self.b.settled(args, own), (given, left), args)
        for args in (cases[3], cases[4], ["--settings", '{"env":"x"}']):
            with self.assertRaisesRegex(ValueError, r"^git_push of \S+/handoff\.conf cannot be put into the --settings of its line \(" + re.escape(args[1])):
                self.b.settled(args, own)
        self.assertEqual(self.b.by_hand("opus", compact="30", args=["go"]), ["claude", "--model", "opus", "--settings", off(
            {"env": {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "30", **self.b.PUSH_OFF}, "permissions": self.PUSH["permissions"]}), "go"])

    def test_git_pushes_nothing_with_these_variables_however_it_is_called(self):
        """The rule reads a command's text; what it cannot read, git refuses itself, in words that name the line."""
        up, repo = self.tmp / "up.git", self.tmp / "repo"
        env = {"HOME": str(self.tmp), "PATH": self.env["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}

        def run(command, off=True):
            done = subprocess.run(["sh", "-c", command], cwd=repo, env={**env, **(self.b.PUSH_OFF if off else {})}, capture_output=True, text=True)
            return done.returncode, done.stdout + done.stderr
        repo.mkdir()
        code, said = run(f"git init -q --bare {up} && git init -q . && git config user.name t && git config user.email t@t && git commit -q --allow-empty -m one "
                         f"&& git remote add origin {up} && git config alias.p push && printf 'git push origin HEAD:refs/heads/s' > ship.sh", False)
        self.assertEqual(code, 0, said)
        there = lambda: run(f"git --git-dir {up} for-each-ref --format='%(refname:short)'", False)[1].split()
        for n, command in enumerate(("git push origin HEAD:refs/heads/{}", "git -C . push origin HEAD:refs/heads/{}", "git -c a.b=c push origin HEAD:refs/heads/{}",
                                     "git p origin HEAD:refs/heads/{}", "sh ship.sh", f"git push {up} HEAD:refs/heads/{{}}", "git push --all")):
            code, said = run(command.format(f"b{n}"))
            self.assertEqual((code != 0, there()), (True, []), command)
            self.assertIn("'git-push-is-off-in-handoff.conf'", said, command)
        for own in (f"remote.origin.pushurl {up}", f"url.{self.tmp}/.pushInsteadOf {self.tmp}/"):  # where a remote's push address is not git's to rewrite
            run(f"git config {own}", False)
            for command in ("git push origin HEAD:refs/heads/b", "sh ship.sh"):
                self.assertEqual((run(command)[0] != 0, there()), (True, []), (own, command))
            run(f"git config --unset {own.split()[0]}", False)
        for command in ("git commit -q --allow-empty -m 'push it'", "git fetch -q origin", "echo x > a && git add a && git stash push -q -m x", f"git clone -q {up} ../again"):
            self.assertEqual(run(command)[0], 0, command)
        self.assertEqual((run("git push -q origin HEAD:refs/heads/mine", False)[0], there()), (0, ["mine"]), "without them it pushes")


class OutsideDriver(Case):
    """The same requests, asked of an executable of the user's own, `flowkit-driver-stub`: it
    answers open, list, type, screen, label and close from files and has no answer to pick. Its
    calls are recorded with Enter, Escape and Ctrl-U as R, E and U."""

    def setUp(self):
        super().setUp()
        d = self.tmp
        self.stub("flowkit-driver-stub", f"printf '%s\\n' \"driver $*\" | tr '\\015\\033\\025' 'REU' >> {d}/calls\n"
                                         f"grep -qx \"$1\" {d}/silent && exit 2\n"
                                         f"[ -f {d}/refuse ] && {{ echo 'no room' >&2; exit 1; }}\n"
                                         f"case \"$1\" in\nopen) cat {d}/opened;;\nlist) cat {d}/places;;\n"
                                         f"screen) cat {d}/screen;;\nesac\nexit 0\n")
        (d / "silent").write_text("pick\n")
        (d / "places").write_text("p1\t500\np2\t\n")
        (d / "opened").write_text("p9\n")
        (d / "ps").write_text(f"700 600\n600 500\n{os.getpid()} 500\n")
        self.b.CONF = d / "handoff.conf"
        self.b.CONF.write_text("reporter=on\ndriver=stub\n")
        self.s = self.b.driver()

    def asked(self, **more):
        return self.b.Launch(**{"story": "st", "name": "st-s2", "cwd": str(self.tmp), "args": "--name 'st-s2'", **more})

    def leaves_out(self, *requests):
        (self.tmp / "silent").write_text("".join(f"{r}\n" for r in requests))

    def test_its_command_names_the_config_folder_it_was_launched_from(self):
        """A program that opens its places from a server gives them that server's environment, as tmux does."""
        home = self.tmp / "home"
        for mine, first in ((f"{home}/.claude-work", f"CLAUDE_CONFIG_DIR={home}/.claude-work "), (f"{home}/.claude", ""), (None, "")):
            with mock.patch.dict(os.environ, {"HOME": str(home), **({"CLAUDE_CONFIG_DIR": mine} if mine else {})}):
                self.assertEqual(self.s.make("st-s2", "--name 'st-s2'", self.asked()), "p9")
                self.assertEqual(self.calls()[-1], f"driver open st st-s2 {self.tmp} {first}claude --name 'st-s2'", mine)
                shown = dict(self.s.plan(self.asked(), []).show(self.asked()))["run"]
                self.assertEqual(shlex.split(shown)[-1], f"{first}claude --name 'st-s2'", "a dry run says the same")

    def test_the_driver_is_the_one_handoff_conf_names(self):
        path = str(self.tmp / "bin" / "flowkit-driver-stub")
        self.assertIsInstance(self.s, self.b.Driver)
        self.assertEqual((self.s.name, self.s.program, self.s.path, self.s.available()), ("stub", "flowkit-driver-stub", path, True))
        self.assertIs(self.b.driver("stub"), self.s)
        self.assertIs(self.b.terminal(), self.s, "a session in a terminal runs in the driver's places")
        self.assertEqual((self.b.driver("tmux"), self.b.driver("background")), (self.b.TMUX, self.b.BACKGROUND))
        for line, named in (("driver=tmux", self.b.TMUX), ("driver=background", self.b.BACKGROUND), ("", self.b.TMUX),
                            ("driver=nope", None), ("driver=../bin/flowkit-driver-stub", None), ("driver = stub ", self.s)):
            self.b.CONF.write_text(f"{line}\n")
            self.assertIs(self.b.driver(), named, line)
            self.assertIs(self.b.terminal(), self.s if named is self.s else self.b.TMUX, line)
        self.b.CONF.unlink()
        self.assertEqual((self.b.configured(), self.b.driver()), ("tmux", self.b.TMUX))
        self.assertEqual(self.calls(), [], "naming a driver asks it nothing")
        self.stub("flowkit-driver-remote", "exit 0\n")
        self.assertIsNone(self.b.driver("remote"), "the name a Projects thread registers under is no outside driver's")
        self.without("flowkit-driver-stub")
        self.assertEqual((self.b.driver("stub"), self.s.available()), (None, False))

    def test_it_answers_the_requests_of_the_other_two(self):
        for name, value in vars(self.b.Backend).items():
            if inspect.isfunction(value):
                self.assertEqual(inspect.signature(getattr(self.s, name)), inspect.signature(getattr(self.b.Backend(), name)), name)
        self.assertEqual((self.s.target(), self.s.last_input(), self.s.marked("p1")), ("", None, ("", False)))

    def test_a_session_is_found_through_the_processes_above_it_up_to_the_place_s_own(self):
        self.assertEqual(self.s.locate(pid=700), self.b.Place("p1", False, None))
        self.assertEqual((self.s.locate(pid=999), self.s.locate(sid=SID), self.s.here()), (None, None, self.b.Place("p1", False, None)))
        self.calls()
        find = self.s.finder()
        self.assertEqual(self.calls(), ["driver list"])
        self.assertEqual((find(700).id, find(600).id, find(1), self.calls()), ("p1", "p1", None, []))
        (self.tmp / "ps").write_text("700 600 claude --print --sdk-url wss://example.test/v1/session/abc\n"
                                     "600 500 claude remote-control\n710 500 claude --model x\n")
        self.assertEqual((self.s.locate(pid=700), self.s.locate(pid=600), self.s.locate(pid=710).id), (None, self.b.Place("p1", False, None), "p1"),
                         "a thread of a Remote Control bridge is not in the place its bridge runs in")
        self.leaves_out("list")
        self.assertEqual((self.s.locate(pid=700), self.s.places()), (None, []), "a driver with no list has no place for anyone")

    def test_places_are_the_driver_s_list_with_what_the_file_keeps_for_each(self):
        blank = {"sess": "", "widx": "", "pidx": "", "cmd": "", "hold": "", "rung": "", "parked": "", "title": ""}
        self.assertEqual(self.s.places(), [
            {"id": "p1", "pid": "500", "wid": "p1", "wname": "-", "story": "", "slug": "", "born": "", **blank},
            {"id": "p2", "pid": "", "wid": "p2", "wname": "-", "story": "", "slug": "", "born": "", **blank}])
        self.b.launched("stub", "p1", "st")
        self.b.launched("stub", "p2", "adhoc", adhoc=True)
        one, two = self.s.places()
        self.assertEqual((one["story"], one["slug"], one["wname"], one["born"].isdigit()), ("st", "st", "st", True))
        self.assertEqual((two["story"], two["slug"], self.s.story("p1"), self.s.story("p2")), ("adhoc", "", "st", ""))
        entry = self.b.register(SID, "stub", "p1", pid=700)
        self.assertEqual((entry["story"], self.b.kept()["places"].get("stub p1")), ("st", None), "the session took the record over")
        self.assertEqual((self.s.story(self.b.Place("p1", False, None)), self.s.places()[0]["slug"]), ("st", "st"))
        panes = dict(zip(("pid", "id", "sess", "wid", "widx", "wname", "pidx", "cmd", "story", "slug", "hold", "born", "rung",
                          "parked", "title"), range(15)))
        self.assertEqual(set(one), set(panes), "the keys of a tmux pane")

    def test_a_line_is_its_characters_then_enter_after_the_pause(self):
        self.assertEqual(self.s.type("p1", "hello"), "")
        self.assertEqual((self.calls(), self.slept), (["driver type p1 hello", "driver type p1 R"], [self.b.PAUSE]))
        self.assertEqual(self.s.type(self.b.Place("p1", False, None), "hello", self.b.OVER), "")
        self.assertEqual(self.calls(), ["driver type p1 Uhello", "driver type p1 R"])
        self.assertEqual(self.s.type("p1", "hello", self.b.ESCAPE, settled=lambda: True), "")
        self.assertEqual(self.calls(), ["driver type p1 E", "driver type p1 Uhello", "driver type p1 R"])
        self.assertEqual(self.s.type("p1", "hello", self.b.ESCAPE, settled=lambda: False), "not settled")
        self.assertEqual((self.calls(), self.s.escape("p1"), self.calls()), (["driver type p1 E"], True, ["driver type p1 E"]))
        self.slept.clear()
        self.assertEqual(self.s.type("p1", "one\ntwo", self.b.OVER), "")
        self.assertEqual(self.calls(), ["driver type p1 UE[200~oneRtwoE[201~", "driver type p1 R"], "several lines: one paste, then Enter")
        self.assertEqual(self.s.key("p1", ["down", "2", "enter"]), "")
        self.assertEqual((self.calls(), self.slept), (["driver type p1 E[B", "driver type p1 2", "driver type p1 R"], [self.b.PAUSE] * 3))
        self.assertEqual((self.s.raw("p1", b"\x1b[A"), self.s.raw(self.b.Place("p1", False, None), "\u00e9x".encode())), ("", ""))
        self.assertEqual(self.calls(), ["driver type p1 E[A", "driver type p1 \u00e9x"], "a key's bytes: one request, its characters")
        self.assertEqual((self.s.raw("p1", b"a\x00"), self.calls()), ("not typed", []), "byte 0 is no part of an argument")
        self.assertEqual((self.s.shot("p1"), self.s.above("p1", 5)), (None, None), "a driver is asked for no frames and no history")
        (self.tmp / "refuse").write_text("")
        self.assertEqual((self.s.type("p1", "hello"), self.s.escape("p1"), self.s.key("p1", ["enter"])), ("not typed", False, "not typed"))
        self.assertEqual(self.s.raw("p1", b"x"), "not typed")

    def test_a_key_s_bytes_reach_the_driver_as_given_under_another_locale(self):
        """An argument is encoded by the locale: under a Latin-1 one on Linux the two bytes of a
        character, read as UTF-8, would arrive as one, and a character Latin-1 lacks not at all."""
        names = [n for n in ("en_US.ISO8859-1", "en_US.iso88591", "en_US.ISO-8859-1") if subprocess.run(
            [sys.executable, "-c", f"import locale; locale.setlocale(locale.LC_ALL, {n!r})"], capture_output=True).returncode == 0]
        if not names:
            self.skipTest("no Latin-1 locale on this system")
        self.stub("flowkit-driver-stub", f"printf '%s\\n' \"$3\" >> {self.tmp}/typed\n")
        asks = ("import sys\nsys.path.insert(0, sys.argv[1])\nimport backend\n"
                "print([backend.Driver('stub', sys.argv[2]).raw('p1', bytes.fromhex(key)) for key in sys.argv[3:]])\n")
        out = subprocess.run([sys.executable, "-c", asks, str(BACKEND.parent), self.s.path, "c3a9", "e282ac", "ff"], capture_output=True,
                             text=True, env={**self.env, "LC_ALL": names[0], "PYTHONUTF8": "0"})
        self.assertEqual((out.stdout, out.stderr), ("['', '', '']\n", ""))
        self.assertEqual((self.tmp / "typed").read_bytes(), b"\xc3\xa9\n\xe2\x82\xac\n\xff\n")

    def test_a_line_for_a_free_box_looks_at_the_screen_the_driver_shows(self):
        for screen, why, draft in (("❯ \n", "", False), ("❯ half typed\n", "draft", True), ("no box here\n", "no prompt box", False),
                                   ("❯ \n Enter to confirm · Esc to cancel\n", "dialog", False)):
            (self.tmp / "screen").write_text(f"above\n{screen}")
            self.assertEqual((self.s.parked("p1"), self.s.draft("p1")), (why, draft), screen)
            self.calls()
            self.assertEqual(self.s.type("p1", "/cmd", self.b.COMMAND), why)
            self.assertEqual(self.calls(), ["driver screen p1"] + ([] if why else ["driver type p1 /cmd", "driver type p1 R"]))
        self.assertEqual((self.s.screen("p1")[0], self.s.bottom("p1")), (("above", "above"), ["above", "❯ ", " Enter to confirm · Esc to cancel"]))
        self.leaves_out("screen", "pick")
        self.calls()
        self.assertEqual((self.s.screen("p1"), self.s.bottom("p1"), self.s.parked("p1"), self.s.draft("p1")), ([], [], "", False))
        self.assertEqual(self.s.type("p1", "ring", self.b.FREE), "", "with no screen to look at the line is typed")
        self.assertEqual(self.calls(), ["driver screen p1", "driver type p1 ring", "driver type p1 R"], "what it left out is asked once")

    def test_label_close_and_pick(self):
        self.assertIsNone(self.s.label({"p1": "waiting"}, {"p1": (1, "needs you")}))
        self.assertEqual(self.calls(), ["driver list", "driver label p1 waiting", "driver label p2 "])
        self.assertEqual((self.s.close("p1"), self.s.pick("p1"), self.s.pick("p2", "client")), (True, False, False))
        self.assertEqual(self.calls(), ["driver close p1", "driver pick p1"], "a request it has no answer to is asked once")
        (self.tmp / "refuse").write_text("")
        self.assertEqual((self.s.label({}, {}), self.s.close("p1")), (False, False))

    def test_a_launch_opens_a_place_and_waits_until_claude_lists_the_session_under_it(self):
        (self.tmp / "places").write_text("p9\t500\n")
        (self.tmp / "screen").write_text("connect: https://claude.ai/code/session_AB12 (open)\n")
        self.agents([{"name": "st-s2", "pid": 700}, {"name": "st-report", "pid": 600}])
        asked, said = self.asked(reporter="st-report", reporter_args="--name 'st-report'"), []
        plan = self.s.plan(asked, [])
        run = f"flowkit-driver-stub open st st-s2 {self.tmp} " + "'claude --name '\"'\"'st-s2'\"'\"''"
        self.assertEqual((plan.reporter, plan.show(asked)), ("first", [("driver", "stub"), ("run", run)]))
        self.assertEqual(self.s.plan(asked, [{"name": "st-report"}]).reporter, "", "a story's reporter that runs is not started again")
        self.calls()
        opened = list(self.s.open(asked, plan, said.append))
        link = "https://claude.ai/code/session_AB12"
        self.assertEqual([(o.name, o.place, o.where, o.up, o.rc, o.created, o.tried, o.parked) for o in opened],
                         [("st-report", "p9", "driver=stub id=p9", True, link, 1, 1, ""),
                          ("st-s2", "p9", "driver=stub id=p9", True, link, 1, 1, "")])
        calls = self.calls()
        self.assertEqual([c for c in calls if c.startswith("driver open")],
                         [f"driver open st st-report {self.tmp} claude --name 'st-report'",
                          f"driver open st st-s2 {self.tmp} claude --name 'st-s2'"])
        self.assertEqual(calls[:2], [c for c in calls if c.startswith("driver open")], "both places are opened before either is waited for")
        claim = self.b.kept()["places"]["stub p9"]
        self.assertEqual((said, self.slept, claim["story"], claim["name"], claim["by"]), ([], [1, 1], "st", "st-s2", os.getpid()))
        self.agents([{"name": "st-s2", "pid": 999}])
        (opened,) = self.s.open(self.asked(rc=False), self.s.plan(self.asked(), []), said.append)
        self.assertEqual((opened.up, opened.rc, len(said)), (False, "off", 1), "a namesake that runs elsewhere is not the session")

    def test_a_driver_that_only_opens_lists_and_types_still_launches(self):
        self.leaves_out("screen", "label", "close", "pick")
        (self.tmp / "places").write_text("p9\t500\n")
        self.agents([{"name": "st-s2", "pid": 700}])
        (opened,) = self.s.open(self.asked(), self.s.plan(self.asked(), []))
        self.assertEqual((opened.up, opened.rc, self.slept), (True, "pending", [1]), "no screen to read a link from: none is waited for")

    def test_a_place_that_is_gone_at_once_is_opened_once_more_then_refused(self):
        (self.tmp / "places").write_text("")
        said, again = [], []
        with self.assertRaises(self.b.Refused) as refused:
            list(self.s.open(self.asked(), self.s.plan(self.asked(), []), said.append, again.append))
        self.assertEqual((refused.exception.why, str(refused.exception)),
                         ("exited", "session 'st-s2' exited twice at start-up; flowkit-driver-stub kept no place for it"))
        self.assertEqual((said, again, self.slept), (["warning: session 'st-s2' exited at start-up in p9; opened again"],
                                                     ["st-s2"], [1] * 6))
        self.assertEqual(len([c for c in self.calls() if c.startswith("driver open")]), 2)
        asked, said = self.asked(reporter="st-report", reporter_args="--name 'st-report'"), []
        with self.assertRaises(self.b.Refused) as refused:
            list(self.s.open(asked, self.s.plan(asked, []), said.append))
        self.assertIn("'st-s2' exited twice", str(refused.exception), "the session's exit is the launch's answer")
        self.assertEqual(said[1], "warning: session 'st-report' exited twice at start-up; flowkit-driver-stub kept no place "
                                  "for it; the story's next launch starts its reporter")

    def test_a_place_that_stays_with_no_session_listed_gets_the_warning(self):
        (self.tmp / "places").write_text("p9\t500\n")
        said = []
        (opened,) = self.s.open(self.asked(), self.s.plan(self.asked(), []), said.append, None, lambda screen: "Do you trust this folder?")
        self.assertEqual((opened.up, opened.tried, opened.parked, len(self.slept)), (False, 1, "Do you trust this folder?", 15))
        (opened,) = self.s.open(self.asked(), self.s.plan(self.asked(), []), said.append, None, lambda screen: "")
        self.assertEqual(said, ["warning: session 'st-s2' is parked at a start-up prompt in p9 (Do you trust this folder?); answer it there",
                                "warning: no session 'st-s2' came up in p9 within 15s; look at it (a folder trust prompt?)"])

    def test_a_driver_that_opens_nothing_is_a_launch_refused(self):
        for setup, text in ((lambda: (self.tmp / "opened").write_text(""), "flowkit-driver-stub open gave no place"),
                            (lambda: (self.tmp / "refuse").write_text(""), "no room"),
                            (lambda: ((self.tmp / "refuse").unlink(), self.leaves_out("open")), "flowkit-driver-stub open gave no place")):
            setup()
            with self.assertRaises(self.b.Refused) as refused:
                list(self.s.open(self.asked(), self.s.plan(self.asked(), [])))
            self.assertEqual((refused.exception.why, str(refused.exception)), ("failed", text))
        self.assertEqual(self.b.kept()["places"], {}, "nothing was opened, nothing is written")


class Workspaces(Case):
    """Which workspace a launch belongs to, and what a session's entry says of it."""

    def conf(self, text):
        self.b.WORKSPACES.write_text(text)

    def story(self, slug, *lines):
        path = self.b.STATE.parent.parent / "stories" / f"{slug}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {slug}\n" + "".join(line + "\n" for line in lines))

    def test_the_list_is_read_with_default_in_it_listed_or_not(self):
        self.assertEqual(self.b.workspaces(), {"default": {"target": "", "folders": []}}, "no file")
        a, b = self.tmp / "a", self.tmp / "b c"
        self.conf("\n".join(["# mine", "[studio]", "target = srv/studio", f"folder = {a}", f"folder={b}", "", "[ mobile ]",
                             "colour = red", "[default]", "target = srv/main", "[Studio]", "folder = /x", "[studio]",
                             "folder = ~/elsewhere", "just words", "folder = work/here", "[notes] # my notes",
                             "target = srv/notes", "[my notes]", "folder = /y", "[notes", "target = srv/other", "folder = /z"]) + "\n")
        said = []
        self.assertEqual(self.b.workspaces(said.append), {
            "default": {"target": "srv/main", "folders": []},
            "studio": {"target": "srv/studio", "folders": [os.path.realpath(a), os.path.realpath(b),
                                                           os.path.realpath(os.path.expanduser("~/elsewhere"))]},
            "mobile": {"target": "", "folders": []}}, "what stands under a header that is refused reaches no workspace")
        under, name, line = ("it belongs under a [<workspace>] line", "not a workspace's name (lowercase letters, digits and `-`)",
                             "not a workspace's line (`[<name>]` and nothing after it)")
        self.assertEqual(said, ["workspaces.conf:8: not understood: colour = red",
                                f"workspaces.conf:11: {name}: [Studio]",
                                f"workspaces.conf:12: {under}: folder = /x",
                                "workspaces.conf:15: not understood: just words",
                                "workspaces.conf:16: not a folder's whole path (it starts with `/` or `~/`): folder = work/here",
                                f"workspaces.conf:17: {line}: [notes] # my notes",
                                f"workspaces.conf:18: {under}: target = srv/notes",
                                f"workspaces.conf:19: {name}: [my notes]",
                                f"workspaces.conf:20: {under}: folder = /y",
                                f"workspaces.conf:21: {line}: [notes",
                                f"workspaces.conf:22: {under}: target = srv/other",
                                f"workspaces.conf:23: {under}: folder = /z"])
        self.assertEqual(self.b.workspaces(), self.b.workspaces(said.append), "read the same with nobody to tell")

    def test_a_launch_s_workspace_is_the_first_of_five_that_names_one(self):
        repo, shared = self.tmp / "repo", self.tmp / "shared"
        self.conf(f"[studio]\nfolder = {repo}\nfolder = {shared}\n[mobile]\nfolder = {shared}\n[notes]\n")
        self.story("st", "> launched st-s1 · 2026-01-01 10:00", "> workspace st-s1 · 2026-01-01 10:00 · mobile")
        w = self.b.workspace
        self.assertEqual(w("st", "notes", "studio", str(repo)), ("mobile", "story"), "the story's own, whatever else is said")
        self.assertEqual(w("new", "notes", "studio", str(repo)), ("notes", "asked"), "a story with no line yet")
        self.assertEqual(w("new", "", "studio", str(repo)), ("studio", "spawner"))
        self.assertEqual(w("new", "", "", str(repo / "deep" / "er")), ("studio", "folder"), "a folder under a listed one")
        self.assertEqual(w("new", "", "", str(shared)), ("default", ""), "a folder two workspaces list decides nothing")
        self.assertEqual(w("new", "", "", str(self.tmp / "repo-2")), ("default", ""), "a folder beside a listed one")
        self.assertEqual(w("new", "default", "studio", str(repo)), ("default", "asked"), "default can be asked for by name")
        self.assertEqual(w("new", "gone", "gone-too", str(repo)), ("studio", "folder"), "one listed no more names nothing")
        self.assertEqual(w(), ("default", ""))

    def test_a_story_s_workspace_is_the_last_line_its_file_has(self):
        self.conf("[studio]\n[mobile]\n")
        self.assertEqual(self.b.story_workspace("st"), "", "no file")
        self.story("st", "> launched a · 2026-01-01 10:00")
        self.assertEqual(self.b.story_workspace("st"), "")
        self.story("st", "> workspace a · 2026-01-01 10:00 · studio", "", "## a · 2026-01-01 11:00", "Next: none",
                   "> workspace b · 2026-01-02 09:00 · mobile", "> launched c · 2026-01-02 09:00")
        self.assertEqual(self.b.story_workspace("st"), "mobile", "moved: the later line counts")
        self.story("st", "> workspace a · 2026-01-01 10:00 · studio", "> workspace b · 2026-01-02 09:00 · gone")
        self.assertEqual(self.b.story_workspace("st"), "", "its last line names one that is listed no more")
        self.story("st", "> workspace a · 2026-01-01 10:00 · studio", "> parked b · 2026-01-02 09:00 · a dialog\u2028> workspace b · x · mobile")
        self.assertEqual(self.b.story_workspace("st"), "studio", "what a line quotes starts no line of its own")
        self.story("st", "> workspace a · 2026-01-01 10:00 · default")
        self.assertEqual((self.b.story_workspace("st"), self.b.story_workspace("../stories/st")), ("default", ""))

    def test_your_priority_mark_on_a_task_is_read_as_the_board_reads_it(self):
        """tests/fixtures/priority-marks.json, whose cases the board's parseStory reads the same (markedPriority)."""
        for case in json.loads((Path(__file__).parent / "fixtures" / "priority-marks.json").read_text(encoding="utf-8")):
            self.story("st")
            (self.b.STATE.parent.parent / "stories" / "st.md").write_bytes(case["text"].encode())
            self.assertEqual((self.b.priority_mark(case["text"]) or None, self.b.story_priority("st") or None),
                             (case["mark"], case["mark"]), case["case"])
        self.assertEqual((self.b.story_priority("gone"), self.b.story_priority("../stories/st")), ("", ""))

    def test_the_spawner_is_the_session_this_process_runs_in(self):
        self.b.register(SID, "tmux", "%7", pid=os.getpid(), workspace="studio")
        self.b.register("s-none", "tmux", "%8", pid=os.getppid())
        self.assertEqual(self.b.spawner(), "", "outside a session")
        for pid, found in ((os.getpid(), "studio"), (os.getppid(), ""), (1, "")):
            with mock.patch.dict(os.environ, {"CLAUDE_PID": str(pid)}):
                self.assertEqual(self.b.spawner(), found, pid)

    def test_a_session_s_entry_holds_its_workspace_and_role(self):
        me = os.getpid()
        plain = self.b.register("s-plain", "tmux", "%1", pid=me)
        self.assertEqual(("workspace" in plain, "role" in plain), (False, False), "nothing named one: nothing is written")
        entry = self.b.register(SID, "tmux", "%7", pid=me, workspace="studio", role="coordinator")
        self.assertEqual((entry["workspace"], entry["role"]), ("studio", "coordinator"))
        cleared = self.b.register("s-cleared", "tmux", "%7", pid=me, workspace="mobile")
        self.assertEqual((cleared["workspace"], cleared["role"], SID in self.b.kept()["sessions"]),
                         ("studio", "coordinator", False), "a /clear: the same process, a new session id, filed as it was")
        self.b.note("s-cleared", workspace="notes")
        again = self.b.register("s-cleared", "tmux", "%7", pid=me, workspace="mobile")
        self.assertEqual(again["workspace"], "notes", "a tag set while it runs stays when it registers once more")
        resumed = self.b.register("s-cleared", "tmux", "%9", pid=1, workspace="mobile")
        self.assertEqual((resumed["workspace"], resumed["role"]), ("notes", "coordinator"),
                         "taken up again in another process: what its story or its folder says moves nothing")
        resumed = self.b.register("s-cleared", "tmux", "%9", pid=os.getppid(), workspace="mobile", asked=True)
        self.assertEqual((resumed["workspace"], resumed["role"]), ("mobile", "coordinator"),
                         "taken up again with flowkit-launch --workspace: its own word counts as a tag does")
        self.b.note("s-cleared", role="")  # what `flowkit-session tag --role -` leaves
        compacted = self.b.register("s-cleared", "tmux", "%9", pid=os.getppid(), role="coordinator")
        cleared = self.b.register("s-new", "tmux", "%9", pid=os.getppid(), role="coordinator")
        self.assertEqual((compacted["role"], cleared["role"]), ("", ""),
                         "a role taken away stays away: for the same session id (a compaction) and a new one (a /clear)")
        self.assertEqual(self.b.register("s-new", "tmux", "%9", pid=me)["role"], "",
                         "taken up again in another process, as a terminal's restore does: still taken away")
        self.assertEqual(self.b.register("s-new", "tmux", "%9", pid=os.getppid(), role="coordinator")["role"], "coordinator",
                         "another process, started as one: flowkit-launch coord's own word")

    def test_a_launch_s_workspace_goes_to_the_session_that_starts_in_its_place(self):
        self.assertTrue(self.b.launched("tmux", "%7", "st", name="st-s2", workspace="studio"))
        self.assertEqual(self.b.kept()["places"]["tmux %7"]["workspace"], "studio")
        entry = self.b.register(SID, "tmux", "%7", "the-tab-s", pid=os.getpid(), workspace="mobile", role="coordinator")
        self.assertEqual((entry["story"], entry["workspace"], "role" in entry), ("st", "studio", False),
                         "the launch's, in place of what the pane and the environment say")
        self.b.launched("tmux", "%8", "st", name="st-s3")
        self.assertNotIn("workspace", self.b.kept()["places"]["tmux %8"])
        self.assertNotIn("workspace", self.b.register("s-3", "tmux", "%8", pid=os.getpid(), workspace="mobile"),
                         "a launch nothing named a workspace for")

    def test_a_background_launch_files_its_session_under_the_workspace(self):
        d = self.tmp
        self.stub("claude", f'case "$1" in\nagents) cat {d}/agents.json;;\n--bg) echo "backgrounded · abc123";;\nesac\nexit 0\n')
        self.agents([{"id": "abc123", "sessionId": SID, "pid": os.getpid(), "kind": "background", "name": "st-s2"}])
        asked = self.b.Launch(story="st", name="st-s2", cwd=str(d), args="--name 'st-s2'", rc=False, workspace="studio")
        list(self.b.BACKGROUND.open(asked, self.b.BACKGROUND.plan(asked, []), [].append))
        self.assertEqual(self.b.kept()["sessions"][SID]["workspace"], "studio")
        self.assertNotIn("role", self.b.kept()["sessions"][SID])
        self.assertIs(self.b.kept()["sessions"][SID]["launched"], True, "its launcher registers it, over no record of a place")
        chief = self.b.Launch(story="coord", adhoc=True, name="studio-coord", cwd=str(d), args="--name 'studio-coord'", rc=False,
                              workspace="studio", role="coordinator", reporter="st-report", reporter_args="--name 'st-report'")
        self.agents([{"id": "abc123", "sessionId": "s-chief", "pid": os.getpid(), "kind": "background", "name": "studio-coord"}])
        opened = list(self.b.BACKGROUND.open(chief, self.b.BACKGROUND.plan(chief, []), [].append))
        entry = self.b.kept()["sessions"]["s-chief"]
        self.assertEqual((entry["workspace"], entry["role"], entry["adhoc"], [o.sid for o in opened]),
                         ("studio", "coordinator", True, ["s-chief", "s-chief"]), "the session's id comes back with the launch")

    def test_a_launch_s_role_goes_to_its_session_and_a_workspace_has_one_coordinator(self):
        me, other = os.getpid(), os.getppid()
        self.assertIsNone(self.b.coordinator("studio"))
        self.assertTrue(self.b.launched("tmux", "%7", "coord", True, "studio-coord", "studio", "coordinator"))
        self.assertEqual(self.b.kept()["places"]["tmux %7"]["role"], "coordinator")
        self.assertIsNone(self.b.coordinator("studio"), "a launch's own claim is not in its way")
        with mock.patch.object(self.b.os, "getpid", return_value=other):
            self.assertEqual(self.b.coordinator("studio"), ("", {"backend": "tmux", "place": "%7", "name": "studio-coord"}),
                             "to another launch it is the one being started")
            self.assertIsNone(self.b.coordinator("mobile"))
        entry = self.b.register(SID, "tmux", "%7", pid=me, workspace="mobile", role="")
        self.assertEqual((entry["workspace"], entry["role"], entry["adhoc"]), ("studio", "coordinator", True),
                         "the launch's role, with nothing in the session's environment")
        self.assertEqual(self.b.coordinator("studio"), (SID, {"backend": "tmux", "place": "%7", "name": None}))
        self.assertIsNone(self.b.coordinator(self.b.DEFAULT))
        self.b.register("s-own", "tmux", "%8", pid=other, role="coordinator")
        self.assertEqual(self.b.coordinator(self.b.DEFAULT)[0], "s-own", "one filed under no workspace is default's")
        self.b.note("s-own", role="")
        self.assertIsNone(self.b.coordinator(self.b.DEFAULT), "a role taken away")
        gone = subprocess.Popen(["true"])
        gone.wait()
        self.b.note(SID, pid=gone.pid)
        self.assertIsNone(self.b.coordinator("studio"), "a coordinator whose process went is none")
        self.b.launched("tmux", "%9", "st", name="st-s2", workspace="studio")
        self.b.launched("tmux", "%9", "st", name="st-report", workspace="studio")
        self.assertNotIn("role", self.b.kept()["places"]["tmux %9"], "a launch without a role writes none")

    def test_a_place_is_made_without_the_caller_s_own_workspace_and_role(self):
        with mock.patch.dict(os.environ, {"FLOWKIT_WORKSPACE": "studio", "FLOWKIT_ROLE": "coordinator", "FLOWKIT_TARGET": "s/m"}):
            env = self.b.cleaned()
        self.assertEqual((env.get("FLOWKIT_WORKSPACE"), env.get("FLOWKIT_ROLE"), env.get("FLOWKIT_TARGET")), (None, None, "s/m"))


if __name__ == "__main__":
    unittest.main()
