"""
Sliding dovetail joints.

A tail and its socket share a local frame, so mating parts are placed at the same location: the joint surface is at Z=0
with the profile extending toward local -Z, sliding toward local +Y from the open entry at Y=0 to the stop at Y=length.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, degrees

from build123d import Align, BasePartObject, Mode, Plane, Pos, Rectangle, RotationLike, Sketch, Trapezoid, extrude

from bd_util.fab import CLEARANCE, EPSILON


@dataclass(frozen=True)
class DovetailProfile:
    """
    Args:
        neck_width: narrow width, at the joint surface
        tail_width: wide width, at the full depth
        depth: from the neck to the wide end of the tail
    """

    neck_width: float
    tail_width: float
    depth: float

    def sketch(self, clearance: float = 0.0) -> Sketch:
        """In XY, with the neck at Y=0 and extending toward -Y. Clearance is per side, along X only."""
        angle = degrees(atan2(self.depth, (self.tail_width - self.neck_width) / 2))
        return Trapezoid(self.tail_width + 2 * clearance, self.depth, angle, align=(Align.CENTER, Align.MAX))


class DovetailTail(BasePartObject):
    def __init__(
        self,
        profile: DovetailProfile,
        length: float,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.ADD,
    ):
        part = extrude(Plane.XZ * profile.sketch(), length, dir=(0, 1, 0))
        super().__init__(part=part, align=None, rotation=rotation, mode=mode)


class DovetailSocket(BasePartObject):
    """Socket for a DovetailTail. The floor and stop have no clearance, since the tail seats against them.

    This adds fab.EPSILON to the cut past the joint surface and the entry.

    Args:
        clearance: per side, of the width. None uses fab.CLEARANCE.
    """

    def __init__(
        self,
        profile: DovetailProfile,
        length: float,
        clearance: float | None = None,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        clearance = CLEARANCE.get(clearance)
        epsilon = EPSILON.get()
        opening = Rectangle(profile.neck_width + 2 * clearance, epsilon, align=(Align.CENTER, Align.MIN))
        socket_sketch = profile.sketch(clearance) + opening
        hole_part = extrude(Pos(0, -epsilon, 0) * (Plane.XZ * socket_sketch), length + epsilon, dir=(0, 1, 0))
        super().__init__(part=hole_part, align=None, rotation=rotation, mode=mode)
