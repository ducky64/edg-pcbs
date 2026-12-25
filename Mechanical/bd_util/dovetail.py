"""
Sliding dovetail joints.

A tail and its socket share a local frame, so mating parts are placed at the same location: the joint surface is at Z=0
with the profile extending toward local -Z, sliding toward local +Y from the open entry at Y=0 to the stop at Y=length.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, degrees, radians, sin

from build123d import Align, BasePartObject, Mode, Plane, Pos, Rectangle, RotationLike, Sketch, Trapezoid, extrude

from bd_util.fab import CLEARANCE, EPSILON


@dataclass(frozen=True)
class DovetailProfile:
    """Sketches are in XY, with the neck at Y=0 and extending toward -Y.

    Args:
        neck_width: narrow width, at the joint surface
        tail_width: wide width, at the full depth
        depth: from the neck to the wide end of the tail
    """

    neck_width: float
    tail_width: float
    depth: float

    @property
    def _angle(self) -> float:
        """Interior angle at the wide end of the tail."""
        return degrees(atan2(self.depth, (self.tail_width - self.neck_width) / 2))

    def tail_sketch(self) -> Sketch:
        return self._sketch()

    def socket_sketch(self, clearance: float | None = None) -> Sketch:
        """For cutting, extending past the neck by fab.EPSILON.

        Args:
            clearance: per side, between the angled faces. None uses fab.CLEARANCE.
        """
        extra_width = 2 * CLEARANCE.get(clearance) / sin(radians(self._angle))
        opening = Rectangle(self.neck_width + extra_width, EPSILON.get(), align=(Align.CENTER, Align.MIN))
        return self._sketch(extra_width) + opening

    def _sketch(self, extra_width: float = 0.0) -> Sketch:
        return Trapezoid(self.tail_width + extra_width, self.depth, self._angle, align=(Align.CENTER, Align.MAX))


class DovetailTail(BasePartObject):
    def __init__(
        self,
        profile: DovetailProfile,
        length: float,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.ADD,
    ):
        part = extrude(Plane.XZ * profile.tail_sketch(), length, dir=(0, 1, 0))
        super().__init__(part=part, align=None, rotation=rotation, mode=mode)


class DovetailSocket(BasePartObject):
    """Socket for a DovetailTail. The floor and stop have no clearance, since the tail seats against them.

    This adds fab.EPSILON to the cut past the joint surface and the entry.

    Args:
        clearance: per side, between the angled faces. None uses fab.CLEARANCE.
    """

    def __init__(
        self,
        profile: DovetailProfile,
        length: float,
        clearance: float | None = None,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        epsilon = EPSILON.get()
        sketch = Pos(0, -epsilon, 0) * (Plane.XZ * profile.socket_sketch(clearance))
        hole_part = extrude(sketch, length + epsilon, dir=(0, 1, 0))
        super().__init__(part=hole_part, align=None, rotation=rotation, mode=mode)
