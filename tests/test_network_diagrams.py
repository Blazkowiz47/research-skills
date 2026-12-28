"""Exercise the actual browser renderer against the bundled records and a fork in the graph."""
import json
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET


SKILL = Path(__file__).resolve().parents[1] / "technical-diagrams"
SCRIPT = SKILL / "scripts/render_network.py"


def example(name):
    return json.loads((SKILL / "assets/examples" / (name + ".json")).read_text(encoding="utf-8"))


class NetworkDiagrams(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            runpy.run_path(str(SCRIPT))["browser"]()
        except ValueError as exc:
            raise unittest.SkipTest(str(exc)) from exc

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="network test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def cli(self, record, *options, expected=0):
        source = self.root / "input.json"
        source.write_text(json.dumps(record), encoding="utf-8")
        result = subprocess.run([sys.executable, "-IB", str(SCRIPT), str(source), *options],
                                cwd=self.root, capture_output=True, text=True, timeout=100)
        self.assertEqual(result.returncode, expected, result.stderr)
        return result

    def test_examples_all_layouts(self):
        result = self.cli([example("convnext"), example("deit")], "--check")
        self.assertIn("6 layouts", result.stdout)
        self.assertEqual([p.name for p in self.root.iterdir()], ["input.json"])

    def test_editable_layers_and_scaled_preview(self):
        record = example("deit")
        record["name"] = "A & B </script> <tag>"
        self.cli(record, "figure", "--scale", "2")
        svg = ET.parse(self.root / "figure.svg").getroot()
        self.assertTrue(svg.find("{*}title").text.startswith(record["name"]))
        self.assertIsNone(svg.find(".//{*}image"))
        labels = [node.text for node in svg.findall(".//{*}text")]
        self.assertIn("×12", labels)
        self.assertTrue(set(map(str, range(1, 13))) <= set(labels))
        self.assertTrue({"Q", "K", "V", "198×192", "16×16", "stride 16"} <= set(labels))
        png = (self.root / "figure.png").read_bytes()
        self.assertEqual(png[:8], bytes.fromhex("89504e470d0a1a0a"))
        self.assertEqual(struct.unpack(">II", png[16:24]), (2040, int(svg.get("height")) * 2))

    def test_vertical_path_and_side_annotations(self):
        record = example("convnext")
        for width in (360, 680, 1020):
            with self.subTest(width=width):
                self.cli(record, "figure", "--width", str(width))
                root = ET.parse(self.root / "figure.svg")
                for kind, rows in [("main", record["stages"]), ("detail", record["ops"])]:
                    groups = root.findall(f".//{{*}}g[@data-layer='{kind}']")
                    self.assertEqual(len(groups), len(rows))
                    last = 0
                    for group in groups:
                        x, y = map(float, group.get("transform")[10:-1].split())
                        self.assertEqual(x, width / 2)
                        self.assertGreater(y, last)
                        last = y
                labels = {node.text: float(node.get("x")) for node in root.findall(".//{*}text")}
                self.assertLess(labels["Stage 1"], width / 2)
                self.assertLess(labels["56×56×96"], width / 2)
                self.assertGreater(labels["Input"], width / 2)

    def test_feedback_and_routing_on_the_main_path(self):
        record = dict(example("convnext"), stages=[
            ["tokens", "State", "B×64×192", "Previous state", 1],
            ["route", "Select", "B×64", "Choose 16 indices", 1],
            ["tokens", "Gather", "B×16×192", "Selected tokens", 1],
            ["head", "Readout", "B×100", "Logits", 1],
        ], focus=2, stageEdges=[[0, 2, "data"], [1, 2, "control"], [2, 0, "loop"]])
        self.cli(record, "recurrent")
        svg = ET.parse(self.root / "recurrent.svg")
        labels = [node.text for node in svg.findall(".//{*}text")]
        self.assertIn("Loop back", labels)
        self.assertIn("Control signal", labels)
        record["stageEdges"] = [[0, 2, "loop"]]
        self.assertIn("direction", self.cli(record, "--check", expected=2).stderr)

    def test_side_readout_does_not_feed_the_state_update(self):
        record = dict(example("convnext"), ops=[
            ["tokens", "State", "8×64"], ["attn", "Transform", "2 heads"],
            ["head", "Readout", "10 logits"], ["add", "Update", "State plus transform"],
        ], edges=[[0, 3, "skip"], [1, 3, "data"], [3, 0, "loop"]])

        def arrows(name):
            self.cli(record, name)
            # A wire consists of a stroked line and its filled arrowhead.
            root = ET.parse(self.root / (name + ".svg"))
            return sum(group[1].get("fill") is not None
                       for group in root.findall(".//{*}g") if len(group) == 2 and group[0].get("stroke"))

        serial = arrows("serial")
        record["breakBefore"] = [3]
        self.assertEqual(arrows("fork"), serial - 1)
        record["breakBefore"] = [2]
        self.assertIn("data input", self.cli(record, "--check", expected=2).stderr)

    def test_invalid_wiring_or_stage_fails_before_export(self):
        for change, reason in [({"focus": 50}, "focus"), ({"edges": [[0, 2, "skip"]]}, "add"),
                               ({"edges": [[0, 5, "loop"]]}, "direction"), ({"edges": [[1, 100, "data"]]}, "index")]:
            with self.subTest(change=change):
                result = self.cli(dict(example("convnext"), **change), "bad", expected=2)
                self.assertIn(reason, result.stderr)
                self.assertFalse((self.root / "bad.svg").exists())
                self.assertFalse((self.root / "bad.png").exists())
