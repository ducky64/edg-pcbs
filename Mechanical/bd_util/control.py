"""
Panel cutouts for board-mounted user controls, like keyswitches and encoders.

Origin is on the board top surface at the footprint center, cutting toward local +Z (away from the board) up to height.
"""

from __future__ import annotations

from build123d import Align, BasePartObject, Box, Mode, Pos, Rectangle, RotationLike, extrude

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
        self.hole_height = height = hole_depth(height)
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
    """Bourns PEC11S SMD encoder, with the terminal rows on the local +/-Y sides. This cuts:
      1. the body, up to height
      2. the six solder tabs around the body, up to TABS_HEIGHT: one on each +/-X side, and one at each corner
         extending toward +/-Y

    This doesn't include the electrical terminals between the corner tabs, which extend about 1mm past the body.

    Args:
        height: of the body cut
        clearance: per side, and above the tabs
    """

    BODY_WIDTH = 11.7  # X
    BODY_LENGTH = 14.2  # Y
    BODY_HEIGHT = 4.5  # from the board, excluding the bushing
    TABS_HEIGHT = 1.55  # from the board, not dimensioned in the datasheet but measured from its (to scale) side view
    SIDE_TABS_SPAN = 15.0  # X, across both tabs
    SIDE_TABS_WIDTH = 3.0  # Y
    CORNER_TABS_SPAN = 18.0  # Y, across both tabs
    CORNER_TABS_GAP = 8.1  # X, between tabs, which are flush with the body on the outside

    def __init__(
        self,
        height: float | None = None,
        clearance: float | None = None,
        rotation: RotationLike = (0, 0, 0),
        mode: Mode = Mode.SUBTRACT,
    ):
        self.hole_height = hole_depth(height)
        clearance = CLEARANCE.get(clearance)
        profile = Rectangle(self.BODY_WIDTH + 2 * clearance, self.BODY_LENGTH + 2 * clearance)
        hole_part = extrude(profile, self.hole_height)

        tabs_height = self.TABS_HEIGHT + clearance
        align = (Align.CENTER, Align.CENTER, Align.MIN)
        hole_part += Box(
            self.SIDE_TABS_SPAN + 2 * clearance, self.SIDE_TABS_WIDTH + 2 * clearance, tabs_height, align=align
        )
        corner_tab_width = (self.BODY_WIDTH - self.CORNER_TABS_GAP) / 2
        corner_tab_x = (self.BODY_WIDTH - corner_tab_width) / 2
        for x in (-corner_tab_x, corner_tab_x):
            # both ends in one, since the middle is within the body
            hole_part += Pos(x, 0, 0) * Box(
                corner_tab_width + 2 * clearance, self.CORNER_TABS_SPAN + 2 * clearance, tabs_height, align=align
            )
        super().__init__(part=hole_part, align=None, rotation=rotation, mode=mode)
