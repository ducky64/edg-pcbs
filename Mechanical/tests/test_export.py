import io
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from build123d import Box, Color, Pos, Rot, import_step

from bd_util.export import ExportPart, export_parts


class ExportPartsTest(unittest.TestCase):
    def setUp(self):
        temp_dir = TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.output_dir = Path(temp_dir.name) / "generated"  # created by the export
        self.box = ExportPart("box", Box(1, 2, 3), Color(1, 0, 0), Rot(180, 0, 0))
        self.pair = ExportPart("pair", Pos(5, 0, 0) * Box(1, 1, 1) + Pos(8, 0, 0) * Box(1, 1, 1), Color(0, 1, 0), None)

    def export(self, name, parts):
        with redirect_stdout(io.StringIO()):
            export_parts(name, parts, self.output_dir)

    def labels(self, name):
        return [child.label for child in import_step(self.output_dir / f"{name}.step").children]

    def test_no_print_rotation(self):
        self.export("assembly", [self.box, self.pair])
        self.assertEqual({path.name for path in self.output_dir.iterdir()}, {"box.stl", "assembly.step"})
        self.assertEqual(self.labels("assembly"), ["box", "pair_0", "pair_1"])

    def test_shared_part(self):
        self.export("a", [self.box])
        self.export("b", [replace(self.box, print_rotation=None), self.pair])
        self.assertEqual(self.labels("a"), ["box"])
        self.assertEqual(self.labels("b"), ["box", "pair_0", "pair_1"])

    def test_duplicate_names(self):
        with self.assertRaisesRegex(ValueError, "box"):
            self.export("assembly", [self.box, self.box])
        self.assertFalse(self.output_dir.exists())
