from functools import cache
from itertools import product

from bd_warehouse.fastener import HexNut, SocketHeadCapScrew
from build123d import Axis, Box, BuildPart, Face, Kind, Locations, Mode, Part, Plane, Pos, Rot, Shape, extrude, offset

from ..fab import FASTENER_FIT, PRESS_FIT_CLEARANCE
from ..fastener import CaptiveNutHole, PrintabilityBridge
from .utils import GeometryTestCase, cut_block

# shared since these are slow to build, so must not be modified, including by holes adding to hole_locations in BuildPart
_hex_nut = cache(HexNut)
_socket_head_screw = cache(SocketHeadCapScrew)


class CaptiveNutHoleTest(GeometryTestCase):
    SIZES = ("M3-0.5", "M10-1.5")
    # fit only affects the shank and clearance only affects the pocket, so these don't need to be crossed
    FITS = (("Close", -0.05), ("Normal", 0.0), ("Loose", 0.1))
    BRIDGES = (None, PrintabilityBridge())

    GAUGE_STEP = 0.02  # mm, precision to which the pocket size and depth are checked

    @staticmethod
    def _through_block(nut: HexNut, depth: float, bridge: PrintabilityBridge | None) -> Part:
        """A depth thick block, with the hole through it."""
        hole = CaptiveNutHole(nut, depth=depth, bridge=bridge, mode=Mode.PRIVATE)
        drill_tip = -depth - hole.bounding_box().min.Z  # extends past depth
        return cut_block(hole, z=(-drill_tip, 0))

    @staticmethod
    @cache
    def _gauge(size: str, clearance: float) -> Part:
        """A nut solid, seated flush, grown by clearance per side (negative to shrink)."""
        nut = _hex_nut(size)
        plan = offset(nut.nut_plan(), clearance, kind=Kind.INTERSECTION)
        return extrude(plan, nut.nut_thickness, dir=(0, 0, -1))

    @staticmethod
    def _bottom(nut: Shape) -> Face:
        return nut.faces().sort_by(Axis.Z)[0]

    def test_coupon(self):
        self.assert_coupon("captive_nut_hole", self._through_block(_hex_nut("M3-0.5"), 6.0, PrintabilityBridge()))

    def test_fit(self):
        for size, (fit, clearance), bridge in product(self.SIZES, self.FITS, self.BRIDGES):
            with (
                self.subTest(size=size, fit=fit, clearance=clearance, bridge=bridge is not None),
                FASTENER_FIT(fit),
                PRESS_FIT_CLEARANCE(clearance),
            ):
                self._check_fit(size, bridge)

    def _check_fit(self, size: str, bridge: PrintabilityBridge | None):
        nut = _hex_nut(size)
        depth = 3 * nut.nut_thickness
        block = self._through_block(nut, depth, bridge)
        self.assert_valid_solid(block)

        clearance = PRESS_FIT_CLEARANCE.get()
        small_gauge = self._gauge(size, clearance - self.GAUGE_STEP)
        large_gauge = self._gauge(size, clearance + self.GAUGE_STEP)
        self.assert_clear(small_gauge, block, "pocket is too small")
        self.assert_interferes(large_gauge, block, "pocket is too large")
        self.assert_interferes(small_gauge.rotate(Axis.Z, 30), block, "nut can spin")

        seated_nut = Pos(0, 0, -nut.nut_thickness) * nut
        self.assertAlmostEqual(seated_nut.bounding_box().max.Z, 0, places=4, msg="nut is not flush")
        inset = self.GAUGE_STEP - min(clearance, 0)  # inset to clear the interference fit
        self.assert_flush(offset(self._bottom(seated_nut), -inset, kind=Kind.INTERSECTION).face(), block)

        # from the far side, with the tip flush with the nut
        screw = Pos(0, 0, -depth) * Rot(180, 0, 0) * _socket_head_screw(size, depth)
        self.assert_clear(screw, block, "screw doesn't fit")

    def test_hole_locations(self):
        for bridge in self.BRIDGES:
            with self.subTest(bridge=bridge is not None):
                nut = HexNut("M3-0.5")  # not shared, for hole_locations
                with BuildPart() as block:
                    Box(30, 30, 8)
                    with Locations((7, 0, 4), (-7, 0, 4)):
                        CaptiveNutHole(nut, bridge=bridge, rotation=(0, 0, 20))  # through
                    with Locations(Plane((0, 15, 0), z_dir=(0, 1, 0))):
                        CaptiveNutHole(nut, depth=6, bridge=bridge)
                self.assert_valid_solid(block.part)
                self.assertEqual(len(nut.hole_locations), 3)
                for location in nut.hole_locations:
                    self.assert_clear(nut.moved(location), block.part)
                    self.assert_flush(self._bottom(nut).moved(location), block.part)
