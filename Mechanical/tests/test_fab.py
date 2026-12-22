import unittest

from bd_warehouse.fastener import HexNut, PanHeadScrew
from build123d import Rectangle

from bd_util.connector import JstShSideEntryHole, MolexKK254Hole, UsbCReceptacleHole
from bd_util.fab import CLEARANCE, EPSILON, FASTENER_FIT, LAYER_HEIGHT, OVERHANG_ANGLE, PRESS_FIT_CLEARANCE, FabVar
from bd_util.fastener import CaptiveNutHole, KeyholeHole, PrintabilityBridge
from bd_util.light_pipe import LightPipe, LightPipeHole
from fab import fab_config


class FabVarTest(unittest.TestCase):
    def test_precedence(self):
        var = FabVar("test", default=1.0)
        self.assertEqual(var.get(), 1.0)
        with var(2.0):
            self.assertEqual(var.get(), 2.0)
            self.assertEqual(var.get(None), 2.0)
            self.assertEqual(var.get(0), 0)
            with var(3.0):
                self.assertEqual(var.get(), 3.0)
            self.assertEqual(var.get(), 2.0)
        self.assertEqual(var.get(), 1.0)

    def test_independent(self):
        a, b = FabVar("same_name", default=1), FabVar("same_name", default=2)
        with a(3):
            self.assertEqual((a.get(), b.get()), (3, 2))

    def test_restored_after_exception(self):
        var = FabVar("test", default=1)
        with self.assertRaises(KeyError), var(2):
            raise KeyError
        self.assertEqual(var.get(), 1)

    def test_validation(self):
        def positive(value):
            return value > 0

        var = FabVar("test_name", default=1, validate=positive)
        with self.assertRaisesRegex(ValueError, "test_name"):
            FabVar("test_name", default=0, validate=positive)
        with self.assertRaisesRegex(ValueError, "test_name"):
            var.get(0)
        with self.assertRaisesRegex(ValueError, "test_name"):
            with var(0):
                self.fail("entered with an invalid value")
        self.assertEqual(var.get(), 1)

    def test_shared_config(self):
        @fab_config()
        def decorated():
            return CLEARANCE.get(), OVERHANG_ANGLE.get()

        for _ in range(2):  # reusable
            self.assertEqual(decorated(), (0.2, 60.0))
        with fab_config(), CLEARANCE(0.3):
            self.assertEqual((CLEARANCE.get(), OVERHANG_ANGLE.get()), (0.3, 60.0))
        self.assertEqual((CLEARANCE.get(), OVERHANG_ANGLE.get()), (0.0, 45.0))
