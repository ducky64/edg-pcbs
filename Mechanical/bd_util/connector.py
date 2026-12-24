"""
Connector cutouts, in board coordinates: placed on the board top surface, with local +Z up from the board.

Side-entry connectors have their origin at the connector mating edge (sometimes the board edge), centered on the
connector width along local X, and face local -Y.
They cut horizontally out through the side wall, by depth outward (Y), or None for through the part.
As placed, this is for a wall on the -Y side of the board, for others rotate about Z: 90 for +X, 180 for +Y, -90 for -X.

Vertical connectors have their origin at the center of the pins, and cut toward local +Z.
"""

from __future__ import annotations

from build123d import (
    Align,
    BasePartObject,
    Box,
    Circle,
    Mode,
    Part,
    Plane,
    Pos,
    Rectangle,
    RectangleRounded,
    RotationLike,
    Sketch,
    extrude,
)

from bd_util._common import hole_depth
from bd_util.fab import CLEARANCE


class _SideEntryHole(BasePartObject):
    """Cuts profile outward (toward local -Y) from the board edge, and optionally body, which is in the local frame.

    profile is as seen facing the connector from outside the board, with X along the board edge and Y up from the board.
    """

    def __init__(
        self, profile: Sketch, depth: float | None, rotation: RotationLike, mode: Mode, body: Part | None = None
    ):
        self.hole_depth = hole_depth(depth)
        hole_part = extrude(Plane.XZ * profile, self.hole_depth)
        if body is not None:
            hole_part += body
        super().__init__(part=hole_part, align=None, rotation=rotation, mode=mode)


class UsbCReceptacleHole(_SideEntryHole):
    """USB Type-C receptacle (XKB_U262-16XN-4BVC11), sitting directly on the board: both the shell over the board, and
    the shell-sized opening through the wall.

    The shell lower half has square corners, for the solder legs.
    """

    _WIDTH = 8.94
    _HEIGHT = 3.15
    _LENGTH = 2.60 + 4.15 + 1.10 / 2  # from the front face, excluding solder tails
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
        legs_profile = Pos(0, -clearance) * Rectangle(
            self._WIDTH + 2 * clearance, self._HEIGHT / 2 + clearance, align=(Align.CENTER, Align.MIN)
        )
        shell = extrude(Plane.XZ * (profile + legs_profile), self._LENGTH + clearance, dir=(0, 1, 0))
        super().__init__(profile, depth, rotation, mode, body=shell)


class MolexKK254Hole(_SideEntryHole):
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


class JstShSideEntryHole(_SideEntryHole):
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


class Pj_036Ah(_SideEntryHole):
    """PJ-036AH barrel jack, sitting directly on the board: both the body over the board, and the hole through the wall
    for the barrel."""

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
        body = Pos(0, -clearance, -clearance) * Box(
            self._BODY_WIDTH + 2 * clearance,
            self._BODY_LENGTH + 2 * clearance,
            self._BODY_HEIGHT + 2 * clearance,
            align=(Align.CENTER, Align.MIN, Align.MIN),
        )
        barrel_profile = Pos(0, self._BARREL_HEIGHT) * Circle(self._BARREL_DIAMETER / 2 + clearance)
        super().__init__(barrel_profile, depth, rotation, mode, body=body)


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
