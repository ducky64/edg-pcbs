"""
Panel cutouts for board-mounted user controls, like keyswitches and encoders.

Origin is on the board top surface at the footprint center, cutting toward local +Z (away from the board) up to height.
"""

from __future__ import annotations

from build123d import BasePartObject, Mode, Pos, Rectangle, RotationLike, extrude

from bd_util._common import hole_depth
from bd_util.fab import CLEARANCE, PRESS_FIT_CLEARANCE


class MxKeyswitchHole(BasePartObject):
    """Cherry MX (and compatible) keyswitch, clipping into a lip in the panel. From the board up, this cuts:
      1. an undercut, for the clips to snap out below the lip
      2. the lip opening, which the clips grip and the housing flange rests on
      3. a recess for the housing flange, in panels taller than LIP_HEIGHT

    Dimensions are from the Cherry MX catalog, which only specifies a sheet metal frame of LIP_THICKNESS.
    The undercut is assumed from stated dimensions.

    Args:
        height: of the whole cut, at least LIP_HEIGHT
        lip_clearance: per side, of the lip opening. None uses fab.PRESS_FIT_CLEARANCE.
        clearance: per side, of the undercut and flange recess
    """

    LIP_HEIGHT = 5.0  # board top to lip top, also the maximum panel height without a flange recess
    LIP_THICKNESS = 1.5
    CUTOUT_SIZE = 14.0  # square
    FLANGE_SIZE = 15.6  # square

    def __init__(
        self,
        height: float | None = None,
        lip_clearance: float | None = None,
        clearance: float | None = None,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        self.hole_height = height = hole_depth(height, "height")
        if height < self.LIP_HEIGHT:
            raise ValueError(f"height {height:.3f} must be at least the lip height {self.LIP_HEIGHT}")
        lip_size = self.CUTOUT_SIZE + 2 * PRESS_FIT_CLEARANCE.get(lip_clearance)
        flange_size = self.FLANGE_SIZE + 2 * CLEARANCE.get(clearance)

        flange_plan = Rectangle(flange_size, flange_size)
        hole_part = extrude(Rectangle(lip_size, lip_size), self.LIP_HEIGHT)
        hole_part += extrude(flange_plan, self.LIP_HEIGHT - self.LIP_THICKNESS)
        if height > self.LIP_HEIGHT:
            hole_part += Pos(0, 0, self.LIP_HEIGHT) * extrude(flange_plan, height - self.LIP_HEIGHT)
        super().__init__(part=hole_part, align=None, rotation=rotation, mode=mode)


class Pec11sHole(BasePartObject):
    """Body of a Bourns PEC11S SMD encoder, with the terminal rows on the local +/-Y sides.

    This doesn't include the solder tabs near the board, which extend out to TABS_WIDTH and TABS_LENGTH.
    """

    BODY_WIDTH = 11.7  # X
    BODY_LENGTH = 14.2  # Y
    BODY_HEIGHT = 4.5  # from the board, excluding the bushing
    TABS_WIDTH = 15.0  # X
    TABS_LENGTH = 18.0  # Y

    def __init__(
        self,
        height: float | None = None,
        clearance: float | None = None,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        self.hole_height = hole_depth(height, "height")
        clearance = CLEARANCE.get(clearance)
        profile = Rectangle(self.BODY_WIDTH + 2 * clearance, self.BODY_LENGTH + 2 * clearance)
        super().__init__(part=extrude(profile, self.hole_height), align=None, rotation=rotation, mode=mode)
