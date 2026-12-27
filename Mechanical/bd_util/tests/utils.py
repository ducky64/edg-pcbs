"""Shared geometry test infrastructure, including coupons: STEP files in the coupons folder, one per generator, for human
review and to detect unintended geometry changes.

After an intended change, update the coupons and review them:

    UPDATE_COUPONS=1 python -m unittest
"""

from __future__ import annotations

import os
import unittest
from datetime import datetime
from pathlib import Path

from build123d import Align, Box, Face, GeomType, Part, Pos, Shape, export_step, import_step

from .fab_config import fab_config

BLOCK_MARGIN = 2.0  # mm, material around a cutter in cut_block.

COUPON_TOLERANCE = 1e-3  # mm^3, total volume added to and removed from the coupon.

OVERLAP_TOLERANCE = 1e-3  # mm^3, overlap volume treated as numerical noise.

FLUSH_TOLERANCE = 1e-3  # mm, distance between surfaces treated as touching.
FLUSH_AREA_TOLERANCE = 1e-3  # mm^2, contact or obstacle area treated as numerical noise.

COUPON_DIR = Path(__file__).parent / "coupons"
FAILED_COUPON_DIR = Path(__file__).parent / "generated"

Margins = tuple[float, float]
DEFAULT_MARGINS = (BLOCK_MARGIN, BLOCK_MARGIN)


def cut_block(
    negative: Part, *, x: Margins = DEFAULT_MARGINS, y: Margins = DEFAULT_MARGINS, z: Margins = DEFAULT_MARGINS
) -> Part:
    """A block around negative (a cutter), with negative cut out.

    Args:
        x, y, z: (min side, max side) material past the bounding box of negative. Zero leaves the cut open on that side,
            and less than zero cuts off the end of negative, e.g. a drill tip.
    """
    bounds = negative.bounding_box()
    low = [bound - margin for bound, (margin, _) in zip(tuple(bounds.min), (x, y, z))]
    high = [bound + margin for bound, (_, margin) in zip(tuple(bounds.max), (x, y, z))]
    size = [high - low for low, high in zip(low, high)]
    return Pos(*low) * Box(*size, align=Align.MIN) - negative


def _volume(shape: Shape | None) -> float:
    """Of a boolean operation result, which is None if empty."""
    return 0.0 if shape is None else sum(solid.volume for solid in shape.solids())


def overlap_volume(a: Shape, b: Shape) -> float:
    return _volume(a & b)


class GeometryTestCase(unittest.TestCase):
    """Runs each test with fab_config, and adds geometry assertions."""

    def setUp(self):
        self.enterContext(fab_config())

    def assert_valid_solid(self, part: Shape) -> None:
        self.assertTrue(part.is_valid)
        self.assertEqual(len(part.solids()), 1)
        self.assertGreater(part.volume, 0)

    def assert_clear(self, a: Shape, b: Shape, msg: str | None = None) -> None:
        self.assertLessEqual(overlap_volume(a, b), OVERLAP_TOLERANCE, msg)

    def assert_interferes(self, a: Shape, b: Shape, msg: str | None = None) -> None:
        self.assertGreater(overlap_volume(a, b), OVERLAP_TOLERANCE, msg)

    def assert_flush(self, face: Face, host: Shape, tol: float = FLUSH_TOLERANCE) -> None:
        """Checks that face (of another part, facing toward host) rests on a flat surface of host, with nothing in host
        obstructing it. Host may have holes under face, as long as some of face is supported.

        This only checks at face, use assert_clear for the rest of the part.
        """
        normal, center = face.normal_at(), face.center()

        def is_opposing(other: Face) -> bool:
            return (other.geom_type == GeomType.PLANE
                and other.normal_at().dot(normal) < -1 + 1e-6  # test faces parallel and opposing
                and abs((other.center() - center).dot(normal)) <= tol  # test faces coplanar
            )

        def host_area(distance: float) -> float:
            """Area of host within face, when face is moved along its normal (into host)."""
            section = face.moved(Pos(*(normal * distance))) & host
            return 0.0 if section is None else sum(section_face.area for section_face in section.faces())

        self.assertTrue(any(is_opposing(other) for other in host.faces()), "no host surface at face")
        # past tol, to avoid coincident surfaces
        self.assertLessEqual(host_area(-2 * tol), FLUSH_AREA_TOLERANCE, "face is obstructed")
        self.assertGreater(host_area(2 * tol), FLUSH_AREA_TOLERANCE, "face is not supported")

    def assert_coupon(self, name: str, part: Part) -> None:
        """Compares part to the coupon, within COUPON_TOLERANCE. With UPDATE_COUPONS set, instead writes the coupon if it
        is missing or different. Cutters should be passed through cut_block."""
        self.assert_valid_solid(part)
        coupon_path = COUPON_DIR / f"{name}.step"
        failed_path = FAILED_COUPON_DIR / coupon_path.name
        failed_path.unlink(missing_ok=True)  # from a previous run
        if coupon_path.exists():
            coupon = import_step(coupon_path)
            self.assert_valid_solid(coupon)
            added, removed = _volume(part - coupon), _volume(coupon - part)
            # the total volume doesn't depend on boolean operations, in case those fail and return nothing
            if max(added + removed, abs(part.volume - coupon.volume)) <= COUPON_TOLERANCE:
                return
            problem = f"differs, with {added:.4f} mm^3 added and {removed:.4f} mm^3 removed"
        else:
            problem = "is missing"

        update = bool(os.environ.get("UPDATE_COUPONS"))
        path = coupon_path if update else failed_path
        path.parent.mkdir(exist_ok=True)
        # fixed timestamp, so files only change with the geometry
        self.assertTrue(export_step(part, path, timestamp=datetime(2000, 1, 1)))
        if not update:
            self.fail(f"coupon {coupon_path} {problem}, see {failed_path}. If intended, update with UPDATE_COUPONS=1")
