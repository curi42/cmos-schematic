"""Checks must catch broken drawings, and the examples must pass.
Run: python3 -m unittest discover -s skills/cmos-schematic/tests   (standard library only)"""
import io
import contextlib
import re
import runpy
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
EX = HERE.parent / "examples"
NL = EX / "netlists"
sys.path.insert(0, str(HERE.parent / "scripts"))
from schem import Schematic  # noqa: E402

NETLISTS = {"inamp": [NL / "inamp.cdl", NL / "ota2s.cdl"]}


def inverter(**mut):
    """Inverter drawn like examples/inv.py; mut switches on one mistake at a time."""
    s = Schematic("inv")
    mp = s.mos("M2", 230, 110, "pmos", body="VDD")
    mn = s.mos("M1", 230, 230, "nmos", body="VSS")
    s.wire(mp["top"], (250, 45 if mut.get("short_supply") else 40))
    s.wire(mn["bot"], (250, 290))
    s.wire(mp["g"], mn["g"])
    if mut.get("diagonal"):
        s.wire((200, 170), (130, 180)); s.dot(200, 170); s.port(130, 180, "in", "left")
    else:
        s.wire((200, 170), (130, 170))
        if not mut.get("no_dot"):
            s.dot(200, 170)
        s.port(130, 170, "in", "left")
    if mut.get("open_drain"):
        s.wire(mp["bot"], (250, 170)); s.wire((250, 180), mn["top"])
    else:
        s.wire(mp["bot"], mn["top"])
    s.wire((250, 170), (340, 170)); s.dot(250, 170)
    s.port(340, 170, "out", "right")
    if mut.get("gate_to_out"):          # wrong: NMOS gate tied to the output instead of the input
        s.label(mn["g"][0], 230, "out", "left")
    s.rail(40, 110, 360, "VDD")
    s.rail(290, 110, 360, "VSS")
    return s


def problems(s, netlist=None, subckt=None):
    with contextlib.redirect_stdout(io.StringIO()):
        out = s.check()
        if netlist:
            out += s.check_netlist(netlist, subckt)
    return out


def has(out, text):
    return any(text in p for p in out)


class Rules(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(problems(inverter(), NL / "inv.cdl"), [])

    def test_supply_short(self):
        out = problems(inverter(short_supply=True))
        self.assertTrue(has(out, "끝이 떠 있는 선"), out)

    def test_diagonal(self):
        self.assertTrue(has(problems(inverter(diagonal=True)), "사선"))

    def test_missing_dot(self):
        self.assertTrue(has(problems(inverter(no_dot=True)), "점 없는 T 접점"))

    def test_off_grid(self):
        s = Schematic("t")
        m = s.mos("M1", 205, 100, "nmos")
        self.assertTrue(has(problems(s), "격자"))

    def test_four_way_and_dot_on_crossing(self):
        s = Schematic("t")
        s.wire((0, 50), (100, 50)); s.wire((50, 0), (50, 100))
        self.assertTrue(has(problems(s), "선 교차"))
        s.dot(50, 50)
        self.assertTrue(has(problems(s), "교차만 하는 곳에 점"))
        s2 = Schematic("t")
        s2.wire((0, 50), (50, 50)); s2.wire((100, 50), (50, 50)); s2.wire((50, 0), (50, 50)); s2.wire((50, 100), (50, 50))
        s2.dot(50, 50)
        self.assertTrue(has(problems(s2), "네 갈래 접점"))

    def test_stray_dot(self):
        s = Schematic("t")
        s.wire((0, 0), (100, 0), (100, 100)); s.port(0, 0, "a"); s.port(100, 100, "b"); s.dot(100, 0)
        self.assertTrue(has(problems(s), "접점이 아닌 곳에 점"))

    def test_wire_through_symbol(self):
        s = Schematic("t")
        m = s.mos("M1", 100, 100, "nmos")
        s.wire((50, 60), (150, 60)); s.wire((110, 40), (110, 160))   # crosses the channel area
        self.assertTrue(has(problems(s), "선이 기호를 가로지름"))

    def test_unconnected_pin_and_label(self):
        s = Schematic("t")
        s.mos("M1", 100, 100, "nmos")
        s.label(300, 300, "x")
        out = problems(s)
        self.assertTrue(has(out, "연결 안 된 단자: M1.g"))
        self.assertTrue(has(out, '선에 안 붙은 label: "x"'))

    def test_two_names_on_one_net(self):
        s = Schematic("t")
        s.wire((0, 0), (100, 0)); s.port(0, 0, "a"); s.port(100, 0, "b")
        self.assertTrue(has(problems(s), "이름이 여러 개"))


class Netlist(unittest.TestCase):
    def test_wrong_connection(self):
        out = problems(inverter(gate_to_out=True), NL / "inv.cdl")
        self.assertTrue(has(out, "[넷리스트]"), out)

    def test_open_connection(self):
        out = problems(inverter(open_drain=True), NL / "inv.cdl")
        self.assertTrue(has(out, "[넷리스트]"), out)

    def test_names_may_differ_and_d_s_may_swap(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.cdl"
            p.write_text(".subckt inv a y p n\nMM2 y a p p pch\nM1 n a y n nch\nMD1 n n n n nch\n.ends\n")
            self.assertEqual(problems(inverter(), p), [])

    def test_device_type_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.cdl"
            p.write_text(".subckt inv in out vdd vss\nMM2 out in vdd vdd nmos\nMM1 out in vss vss nmos\n"
                         "MM3 out in vss vss nmos\n.ends\n")
            out = problems(inverter(), p)
            self.assertTrue(has(out, "그림은 pmos"), out)
            self.assertTrue(has(out, "MM3"), out)

    def test_data_net_and_data_dev(self):
        g = runpy.run_path(str(EX / "ota5t.py"), run_name="example")
        s = g["s"]
        problems(s, NL / "ota5t.cdl")
        svg = s.svg()
        self.assertIn('data-dev="M1"', svg)
        for net in ("tail", "x", "out", "ibias", "inp", "inn", "vdd", "vss"):
            self.assertRegex(svg, 'data-net="%s"' % net)
        self.assertNotIn("\x00", svg)


def ota5t(*edits):
    """examples/ota5t.py with source edits applied (old, new)."""
    src = (EX / "ota5t.py").read_text(encoding="utf-8")
    for a, b in edits:
        assert a in src, a
        src = src.replace(a, b)
    g = {"__name__": "x", "__file__": str(EX / "ota5t.py")}
    exec(compile(src, "ota5t", "exec"), g)
    return g["s"]


def nl_problems(s, netlist=NL / "ota5t.cdl"):
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        out = s.check_netlist(netlist)
    return out, buf.getvalue()


class Diagnosis(unittest.TestCase):
    """The netlist messages must point at the real mistake, once per mistake."""

    def test_short_by_label_names_the_label(self):
        s = ota5t(('s.wire(m3["g"], m4["g"])', 's.wire(m3["g"], m4["g"]); s.label(m4["g"][0], 370, "out", "left")'))
        out, _ = nl_problems(s)
        self.assertEqual(len(out), 1, out)
        self.assertIn("단락", out[0])
        self.assertIn('이름표 "out" (410, 370)', out[0])

    def test_short_by_wire_names_the_wire(self):
        s = ota5t(('s.wire(m2["bot"], m4["top"])',
                   's.wire(m2["bot"], m4["top"]); s.wire((380,370),(380,330),(460,330)); s.dot(380,370); s.dot(460,330)'))
        out, _ = nl_problems(s)
        self.assertEqual(len(out), 1, out)
        self.assertIn("단락", out[0])
        self.assertIn("(380, 330)→(460, 330)", out[0])

    def test_open_shows_the_gap(self):
        s = ota5t(('s.wire(m2["bot"], m4["top"])', 's.wire(m2["bot"], (460, 290)); s.wire((460, 300), m4["top"])'))
        out, _ = nl_problems(s)
        self.assertEqual(len(out), 1, out)
        self.assertIn("끊김", out[0])
        self.assertIn("(460, 290) ↔ (460, 300) (10 px)", out[0])

    def test_wrong_gate_blames_only_that_gate(self):
        s = ota5t(('s.wire(m3["g"], m4["g"])', 's.wire(m3["g"], m4["g"])'),
                  ('s.port(m2["g"][0] + 40, 240, "inn", side="right")', 's.port(m2["g"][0] + 40, 240, "inp", side="right")'))
        out, _ = nl_problems(s)
        joined = " ".join(out)
        self.assertNotIn("M3.", joined)
        self.assertNotIn("M4.", joined)

    def test_names_differ_structure_matches(self):
        s = ota5t(('"M1", 200', '"MP1", 200'), ('"M2", 480', '"MP2", 480'))
        out, info = nl_problems(s)
        self.assertEqual(out, [])
        self.assertIn("MP1↔MM1", info)

    def test_swapped_names_hint(self):
        s = ota5t(('"M1", 200', '"MX", 200'), ('"M2", 480', '"M1", 480'), ('"MX", 200', '"M2", 200'))
        out, _ = nl_problems(s)
        self.assertTrue(has(out, "이름이 뒤바뀐 것 같음"), out)

    def test_size_mismatch(self):
        s = ota5t(("w=96, l=0.53, nf=48", "w=90, l=0.53, nf=48"))
        out, _ = nl_problems(s)
        self.assertEqual(out, ["[넷리스트] M5: W가 다름 (그림 90µm, 넷리스트 96µm)"])

    def test_source_direction(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.cdl"
            p.write_text(".subckt t n vdd vss\nI1 vdd n 10u\nR1 n vss 1k\n.ends\n")
            for arrow, bad in (("down", False), ("up", True)):
                s = Schematic("t")
                s.isource((100, 40), (100, 140), "I1", arrow=arrow)
                s.res((100, 140), (100, 240), "R1")
                s.wire((100, 140), (160, 140)); s.dot(100, 140); s.port(160, 140, "n", "right")
                s.rail(40, 60, 200, "VDD"); s.rail(240, 60, 200, "VSS")
                out = problems(s, p)
                self.assertEqual(has(out, "방향"), bad, out)

    def test_hierarchy_missing_cell_pin(self):
        src = (EX / "inamp.py").read_text(encoding="utf-8").replace('"ibias": "ibias", ', "")
        g = {"__name__": "x", "__file__": str(EX / "inamp.py")}
        exec(compile(src, "inamp", "exec"), g)
        out, _ = nl_problems(g["s"], [NL / "inamp.cdl", NL / "ota2s.cdl"])
        self.assertTrue(has(out, "셀 핀 ibias"), out)


class Shapes(unittest.TestCase):
    def test_wire_past_triangle_corner_is_fine(self):
        s = Schematic("t", rules=True)
        a = s.amp("A1", 100, 100)
        s.wire((170, 70), (170, 40))           # inside the bounding box, outside the triangle
        out = [p for p in problems(s) if "가로지름" in p]
        self.assertEqual(out, [])
        s.wire((120, 60), (120, 140))          # through the triangle
        self.assertTrue(has(problems(s), "가로지름:"), problems(s))

    def test_wire_along_a_lead(self):
        s = Schematic("t")
        m = s.mos("M1", 100, 100, "nmos")
        s.wire((120, 60), (120, 80))           # runs down the drain lead from its pin
        self.assertTrue(has(problems(s), "리드 위에 겹쳐"))

    def test_unnamed_net_has_no_data_net(self):
        s = Schematic("t")
        s.res((100, 40), (100, 140), "R1"); s.res((100, 140), (100, 240), "R2")
        s.wire((100, 140), (160, 140)); s.dot(100, 140); s.wire((160, 140), (160, 200)); s.port(160, 200, "x", "below")
        s.rail(40, 60, 200, "VDD"); s.rail(240, 60, 200, "VSS")
        svg = s.svg()
        self.assertIn('data-net="x"', svg)
        s2 = Schematic("t")
        s2.res((100, 40), (100, 140), "R1"); s2.res((100, 140), (100, 240), "R2")
        s2.rail(40, 60, 200, "VDD"); s2.rail(240, 60, 200, "VSS")
        self.assertNotRegex(s2.svg(), r'data-net="n\d')


class Examples(unittest.TestCase):
    def test_all_examples_pass(self):
        for f in sorted(EX.glob("*.py")):
            with self.subTest(example=f.name), tempfile.TemporaryDirectory() as d:
                g = runpy.run_path(str(f), run_name="example")
                s = g["s"]
                nl = NETLISTS.get(f.stem) or ([NL / (f.stem + ".cdl")] if (NL / (f.stem + ".cdl")).exists() else None)
                with contextlib.redirect_stdout(io.StringIO()):
                    out = s.save(Path(d) / f.stem, png=False, netlist=nl)
                self.assertEqual(out, [], f.name)


if __name__ == "__main__":
    unittest.main()
