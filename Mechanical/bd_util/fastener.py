"""
Fastener holes for 3D printed parts, complementing bd_warehouse.fastener and following its hole conventions:
  - Part objects, usable in BuildPart (at each active location) or algebra mode (as a cutter at the origin)
  - the hole surface is at the local origin, extending into the material toward local -Z
  - depth=None is through the part, in BuildPart only
  - clearance is added to the fastener dimension, so negative is an interference fit
  - fit=None uses fab.FASTENER_FIT
"""

from __future__ import annotations

from dataclasses import dataclass
from math import radians, tan
from typing import Iterable

from build123d import (
    Align,
    BasePartObject,
    Circle,
    Cylinder,
    Kind,
    Mode,
    Part,
    Pos,
    Rectangle,
    Rot,
    RotationLike,
    Sketch,
    SlotCenterToCenter,
    extrude,
    offset,
)
from bd_warehouse.fastener import ClearanceHole, Nut, Screw

from ._common import hole_depth, object_locations
from .fab import EPSILON, FASTENER_FIT, LAYER_HEIGHT, OVERHANG_ANGLE, PRESS_FIT_CLEARANCE, Fit


@dataclass(frozen=True)
class PrintabilityBridge:
    """Makes a pocket printable without support when it opens downward, toward the build plate, by stepping from the
    pocket to the hole so that every bridge is straight and anchored at both ends:
      1. the first (lowest) roof layer bridges across the pocket, as two strips on each side of the hole
      2. the second layer bridges across the first layer perpendicularly, as two strips on each side of the hole,
         leaving a rectangular outline of the hole open
      3. a taper at overhang_angle shrinking the rectangle until it is within the hole

    Fabrication variables are read when the hole is constructed, not when this is.

    Args:
        layer_height: of steps 1 and 2, which should match the print layers. None uses fab.LAYER_HEIGHT.
        angle: default strip direction from local +X, counterclockwise. This default runs flat-to-flat on bd_warehouse
            hex nuts, which have corners on +X.
        overhang_angle: of the taper sides, from the hole axis. None uses fab.OVERHANG_ANGLE.
    """

    layer_height: float | None = None
    angle: float = 90.0
    overhang_angle: float | None = None

    def _plans(self, pocket_plan: Sketch, hole_plan: Sketch, angle: float) -> tuple[Sketch, Sketch]:
        """Returns the strip, as wide as the hole and spanning the pocket, and the bounding rectangle of the hole. Both
        are aligned to angle, and may extend outside of pocket_plan."""
        pocket_bounds = (Rot(0, 0, -angle) * pocket_plan).bounding_box()
        hole_bounds = (Rot(0, 0, -angle) * hole_plan).bounding_box()
        pocket_center, hole_center = pocket_bounds.center(), hole_bounds.center()
        strip = Pos(pocket_center.X, hole_center.Y) * Rectangle(pocket_bounds.size.X, hole_bounds.size.Y)
        rectangle = Pos(hole_center.X, hole_center.Y) * Rectangle(hole_bounds.size.X, hole_bounds.size.Y)
        return Rot(0, 0, angle) * strip, Rot(0, 0, angle) * rectangle

    def _make(
        self,
        pocket_plan: Sketch,
        hole_plan: Sketch,
        pocket_depth: float,
        angle: float | None = None,
        max_depth: float | None = None,
    ) -> Part:
        """In the hole frame, extending down (toward -Z) from the pocket bottom at -pocket_depth, and within
        pocket_plan.

        This doesn't include the hole itself, which the caller must also cut. The taper continues inside the hole until
        the rectangle closes, so blind holes should set max_depth.

        Args:
            hole_plan: must be within pocket_plan, but doesn't need to be centered, convex, or a single face
            angle: strip direction from local +X, counterclockwise. None uses self.angle.
            max_depth: from the hole surface (like pocket_depth), cutting off anything deeper. None is unlimited.
        """
        layer_height = LAYER_HEIGHT.get(self.layer_height)
        overhang_angle = OVERHANG_ANGLE.get(self.overhang_angle)
        if max_depth is not None and not max_depth > pocket_depth:
            raise ValueError(f"max_depth {max_depth:.3f} must exceed the pocket depth {pocket_depth:.3f}")
        if any(face.inner_wires() for face in hole_plan.faces()):
            raise ValueError("hole_plan must not have inner cutouts")
        if sum(face.area for face in (hole_plan - pocket_plan).faces()) > 1e-6:
            raise ValueError("hole_plan must be within pocket_plan")
        strip, rectangle = self._plans(pocket_plan, hole_plan, self.angle if angle is None else angle)

        # stop just short of closing to a line, which is degenerate
        width = min(edge.length for edge in rectangle.edges())
        taper_height = (width - EPSILON.get()) / 2 / tan(radians(overhang_angle))
        if taper_height <= 0:
            raise ValueError(f"hole_plan width {width:.3f} is too small to taper")

        down = (0, 0, -1)
        bridge = extrude(strip, layer_height, dir=down)
        bridge += Pos(0, 0, -layer_height) * extrude(rectangle, layer_height, dir=down)
        bridge += Pos(0, 0, -2 * layer_height) * extrude(rectangle, taper_height, dir=down, taper=overhang_angle)
        height = 2 * layer_height + taper_height
        if max_depth is not None:
            height = min(height, max_depth - pocket_depth)
        bridge &= extrude(pocket_plan, height, dir=down)
        return Pos(0, 0, -pocket_depth) * bridge


class CaptiveNutHole(BasePartObject):
    """Clearance hole with a nut pocket at its surface, like the bd_warehouse ClearanceHole captive_nut option.

    Unlike that option, the pocket is the nut plan (rather than a filleted rectangle) and as deep as the nut,
    retaining it flush.

    In BuildPart, this adds the seated nut locations to fastener.hole_locations, as in bd_warehouse, but also including
    rotation so the nut lines up with the pocket. As in bd_warehouse, these don't include any workplane given to
    BuildPart itself.

    Args:
        fit: of the shank clearance hole and any sacrificial bridge strip
        depth: of the whole hole including the pocket, None is through the part
        nut_clearance: per side, added to the nut plan. None uses fab.PRESS_FIT_CLEARANCE.
        bridge: for printing with the pocket opening downward
    """

    def __init__(
        self,
        fastener: Nut,
        fit: Fit | None = None,
        depth: float | None = None,
        nut_clearance: float | None = None,
        bridge: PrintabilityBridge | None = None,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        self.fit = fit = FASTENER_FIT.get(fit)
        self.bridge = bridge
        self.hole_depth = hole_depth(depth)
        self.pocket_depth = fastener.nut_thickness
        clearance_diameter = fastener.clearance_hole_diameters[fit]
        self.nut_clearance = nut_clearance = PRESS_FIT_CLEARANCE.get(nut_clearance)
        if not self.hole_depth > self.pocket_depth:
            raise ValueError(f"depth {self.hole_depth:.3f} must exceed the pocket depth {self.pocket_depth:.3f}")

        pocket_plan = offset(fastener.nut_plan(), nut_clearance, kind=Kind.INTERSECTION)
        hole_part = extrude(pocket_plan, self.pocket_depth, dir=(0, 0, -1))
        if bridge is not None:
            hole_plan = Sketch() + Circle(clearance_diameter / 2)
            hole_part += bridge._make(pocket_plan, hole_plan, self.pocket_depth, max_depth=self.hole_depth)
        # explicit depth, since a nested object doesn't see the caller's builder
        hole_part += ClearanceHole(
            fastener,
            fit=fit,
            depth=self.hole_depth,
            counter_sunk=False,
            mode=Mode.PRIVATE,
        )

        super().__init__(
            part=hole_part.clean(),
            align=None,
            rotation=rotation,
            mode=mode,
        )
        fastener.hole_locations.extend(
            location * Pos(0, 0, -self.pocket_depth) for location in object_locations(rotation)
        )


class KeyholeHole(BasePartObject):
    """Hangs a part on protruding screws: the head passes through a hole at the origin, then the shank slides along a
    narrower slot, ending just clear of the head hole so the head bears on the slot edges.

    This doesn't add to fastener.hole_locations, since the screw can be in the head hole or at the end of any slot.

    Args:
        angles: slot directions from local +X, counterclockwise
    """

    def __init__(
        self,
        fastener: Screw,
        fit: Fit | None = None,
        depth: float | None = None,
        angles: Iterable[float] = (0,),
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        cut_depth = hole_depth(depth)
        # nominal, since Screw.head_diameter is measured from the model and can be smaller (e.g. countersunk)
        head_diameter = fastener.screw_data.get("dk", fastener.head_diameter)
        slot_width = fastener.clearance_hole_diameters[FASTENER_FIT.get(fit)]
        slot_length = head_diameter / 2 + slot_width / 2  # origin to slot end center

        head_clearance = (slot_width - fastener.thread_diameter) / 2
        head_hole = Cylinder(
            head_diameter / 2 + head_clearance,
          cut_depth,
            align=(Align.CENTER, Align.CENTER, Align.MAX),
        )
        slot_plan = Pos(slot_length / 2, 0) * SlotCenterToCenter(slot_length, slot_width)
        slot = extrude(slot_plan, cut_depth, dir=(0, 0, -1))
        hole_part = head_hole + [Rot(0, 0, angle) * slot for angle in angles]

        super().__init__(
            part=hole_part.clean(),
            align=None,
            rotation=rotation,
            mode=mode,
        )
