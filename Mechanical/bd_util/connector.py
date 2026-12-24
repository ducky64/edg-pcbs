"""
Connector panel cutouts, following the bd_util.fastener hole conventions.

Profile origin is on the board top surface, centered on the connector width along local X, with height along
local +Y. To cut through a wall, place on the wall outer surface at the board top height with local -Z into the
enclosure, e.g. Rot(90, 0, 0) for a -Y wall.

clearance is per side, None uses fab.CLEARANCE.
"""

from __future__ import annotations

from build123d import (
    Align,
    BasePartObject,
    Box,
    Circle,
    Mode,
    Pos,
    Rectangle,
    RectangleRounded,
    RotationLike,
    Sketch,
    extrude,
)

from bd_util._common import hole_depth
from bd_util.fab import CLEARANCE


class _ProfileHole(BasePartObject):
    def __init__(self, profile: Sketch, depth: float | None, rotation: RotationLike, mode: Mode):
        self.hole_depth = hole_depth(depth)
        super().__init__(
            part=extrude(profile, self.hole_depth, dir=(0, 0, -1)),
            align=None,
            rotation=rotation,
            mode=mode,
        )


class UsbCReceptacleHole(_ProfileHole):
    """USB Type-C receptacle shell (XKB_U262-16XN-4BVC11), sitting directly on the board."""

    _WIDTH = 8.94
    _HEIGHT = 3.15
    _LENGTH = 2.60 + 4.15 + 1.10/2  # excluding solder tails
    _RADIUS = 1.25

    def __init__(
        self,
        clearance: float | None = None,
        depth: float | None = None,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        clearance = CLEARANCE.get(clearance)
        profile = Pos(0, -clearance) * RectangleRounded(
            self._WIDTH + 2 * clearance,
            self._HEIGHT + 2 * clearance,
            self._RADIUS + clearance,
            align=(Align.CENTER, Align.MIN),
        )
        super().__init__(profile, depth, rotation, mode)


class MolexKK254Hole(_ProfileHole):
    """Mating crimp housing for a Molex KK 254 header (e.g. PC fan), pins parallel to and resting on the board."""

    _PITCH = 2.54
    _PIN_SIZE = 0.64  # square
    _HOUSING_WIDTH = 6.35  # perpendicular to the pin row
    _HOUSING_LENGTH_2PIN = 4.93  # along the pin row

    def __init__(
        self,
        pins: int,
        clearance: float | None = None,
        depth: float | None = None,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        if pins < 2:
            raise ValueError(f"pins {pins} must be at least 2")
        housing_length = self._HOUSING_LENGTH_2PIN + (pins - 2) * self._PITCH
        clearance = CLEARANCE.get(clearance)
        profile = Pos(0, self._PIN_SIZE / 2) * Rectangle(
            housing_length + 2 * clearance, self._HOUSING_WIDTH + 2 * clearance
        )
        super().__init__(profile, depth, rotation, mode)


class JstShSideEntryHole(_ProfileHole):
    """JST SH side-entry SMD connector, SMxxB-SRSS-TB. 4-pin is used for qwiic.

    protrusions defines whether the cut includes protrusions on the side of the connectors.
    """

    _PITCH = 1.00
    _HOUSING_HEIGHT = 2.9
    _HOUSING_LENGTH_2PIN = 4.00
    _HOUSING_PROTRUSION_LENGTH = 2.0  # both sides

    def __init__(
        self,
        pins: int,
        protrusions: bool = True,
        clearance: float | None = None,
        depth: float | None = None,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        if pins < 2:
            raise ValueError(f"pins {pins} must be at least 2")
        housing_length = self._HOUSING_LENGTH_2PIN + (pins - 2) * self._PITCH
        if protrusions:
            housing_length += self._HOUSING_PROTRUSION_LENGTH
        clearance = CLEARANCE.get(clearance)
        profile = Pos(0, -clearance) * Rectangle(
            housing_length + 2 * clearance,
            self._HOUSING_HEIGHT + 2 * clearance,
            align=(Align.CENTER, Align.MIN),
        )
        super().__init__(profile, depth, rotation, mode)


class Pj_036Ah(BasePartObject):
    """PJ-036AH barrel jack, sitting directly on the board: both the body and the hole for the barrel.

    Unlike the other cutouts, this has geometry on both sides of the origin, which must be at the board edge:
    the body extends toward local +Z (over the board), and the barrel hole toward local -Z (out through the wall).

    depth is of the barrel hole only, from the board edge.
    """

    _BODY_LENGTH = 14.5  # normal to the board edge
    _BODY_WIDTH = 9.0  # along the board edge
    _BODY_HEIGHT = 11.0
    _BARREL_DIAMETER = 6.3
    _BARREL_HEIGHT = 6.5  # centerline, from the board surface

    def __init__(
        self,
        clearance: float | None = None,
        depth: float | None = None,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        clearance = CLEARANCE.get(clearance)
        self.hole_depth = hole_depth(depth)
        body = Pos(0, -clearance, -clearance) * Box(
            self._BODY_WIDTH + 2 * clearance,
            self._BODY_HEIGHT + 2 * clearance,
            self._BODY_LENGTH + 2 * clearance,
            align=(Align.CENTER, Align.MIN, Align.MIN),
        )
        barrel_profile = Pos(0, self._BARREL_HEIGHT) * Circle(self._BARREL_DIAMETER / 2 + clearance)
        super().__init__(
            part=body + extrude(barrel_profile, self.hole_depth, dir=(0, 0, -1)),
            align=None,
            rotation=rotation,
            mode=mode,
        )


class PinHeaderHole(BasePartObject):
    """Mating female housing (e.g. DuPont) for a vertical 2.54mm pin header, centered on the pins along local X.

    Args:
        height: from the board top surface, None is through the part
    """

    _PITCH = 2.54

    def __init__(
        self,
        pins: int,
        rows: int = 1,
        height: float | None = None,
        clearance: float | None = None,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        if pins < 1 or rows < 1:
            raise ValueError(f"pins {pins} and rows {rows} must be at least 1")
        self.hole_height = hole_depth(height)
        clearance = CLEARANCE.get(clearance)
        profile = Rectangle(pins * self._PITCH + 2 * clearance, rows * self._PITCH + 2 * clearance)
        super().__init__(part=extrude(profile, self.hole_height), align=None, rotation=rotation, mode=mode)
