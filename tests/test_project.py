import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/wisheda/scripts"))
import project


class Project(unittest.TestCase):
    def test_stale_does_not_read_old_summary(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            cfg = dict(revision="r", parts={"J":{"state":"verified"}}, reviews={},
                       source="demo.eprj3", pcb="demo", inputs=dict(expected="pins", rules="rules"),
                       concept={"a":{"box":[0,0,0,2,2,2]}, "b":{"box":[1,1,1,3,3,3]}})
            (d/"project.json").write_text(json.dumps(cfg))
            (d/"brief.json").write_text(json.dumps(dict(wish="x", constraints={"x":1}, locked=[])))
            stale = dict(status="stale", changed=["project"])
            with patch.object(project.verify, "compare", return_value=stale):
                r = project.inspect(d/"project.json", run=d)
            self.assertIn(stale, r["blockers"]["schematic"])
            self.assertIn(["collision","a","b"], r["blockers"]["assembly"])

    def test_limits(self):
        item = dict(state="qualified", model="A", source="spec p3", package="P",
                    pinout="1+", basis="bench", limits={"charge_mA": [0, 100]})
        check = lambda v: project.parts({"BAT": item}, {"charge_mA": v})
        self.assertFalse(check(100))
        for v in (101, None, True):
            self.assertTrue(check(v))
        del item["source"]
        self.assertTrue(check(90))
        item["state"] = "placeholder"
        self.assertTrue(check(90))

    def test_stages(self):
        r = project.inspect(ROOT/"examples/power-path/project.json")
        self.assertIn("parts", r["blockers"])
        self.assertIn("missing_board_run", r["blockers"]["schematic"])
        self.assertFalse(r["productionApproved"])

    def test_locked(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            cfg = dict(revision="r", parts={"J": {"state":"candidate"}}, reviews={})
            (d/"project.json").write_text(json.dumps(cfg))
            for name, v in [("base", 1), ("brief", 2)]:
                (d/(name+".json")).write_text(json.dumps(dict(wish="x", constraints={"x":v}, locked=["x"])))
            r = project.inspect(d/"project.json", d/"base.json")
            self.assertEqual(r["next"], "requirements")
