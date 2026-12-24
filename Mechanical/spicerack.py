"""
Modular spice rack: jars lie horizontally on ledges between uprights, which stack with sliding dovetails.

Origin at the front of the first upright and the top of the base, X across columns, Y front to rear (along the jars),
Z up. Jars are level in this frame, and only the base underside is sloped for cant.
Dimensions in mm, angles in degrees. Clearance enlarges receiving features (sockets); parts are nominal.

Geometry depends on the fabrication variables, so generate parts within fab.fab_config().
"""

from dataclasses import dataclass
from math import radians, tan
from pathlib import Path

from build123d import Align, Box, Color, Location, Part, Plane, Polygon, Pos, Rot, Trapezoid, extrude

from bd_util.dovetail import DovetailProfile, DovetailSocket, DovetailTail
from bd_util.export import ExportPart, export_parts
from bd_util.fab import CLEARANCE, EPSILON, OVERHANG_ANGLE
from fab import fab_config


@dataclass(frozen=True)
class SpiceRack:
    """
    Args:
        bay_width: between webs, including clearance around the item
        bay_height: from a ledge to the underside of the ledge above, including clearance
        bay_depth: from the front to the backstop, including the entry ramp
        cant: raises the front, with each row shifted forward to stack vertically
    """

    bay_width: float = 43.0  # exact, including any clearancing
    bay_height: float = 43.0  # exact, including any clearancing
    bay_depth: float = 60.0
    cant: float = 0.0
    n_rows: int = 2
    n_columns: int = 2

    UPRIGHT_THICKNESS = 8.0
    LEDGE_THICKNESS = 4.0
    LEDGE_PROTRUSION = 8.0  # from each side of the web
    RAMP_ANGLE = 30.0  # of the ledge top and bottom faces, from the Y axis
    BACKSTOP_DEPTH = 4.0  # also the socket stop length
    BASE_THICKNESS = 4.0  # at the rear
    BRACE_HEIGHT = 10.0
    BRACE_THICKNESS = 4.0
    BRACE_CAP = 2.0  # closed top of the brace sockets
    # fixed across variants, so joints stay compatible
    DOVETAIL = DovetailProfile(neck_width=UPRIGHT_THICKNESS, tail_width=UPRIGHT_THICKNESS + 2.0, depth=2.0)

    @property
    def pitch_x(self) -> float:
        return self.bay_width + self.UPRIGHT_THICKNESS

    @property
    def pitch_z(self) -> float:
        return self.bay_height + self.LEDGE_THICKNESS

    @property
    def ramp_length(self) -> float:
        return self.LEDGE_THICKNESS / 2 / tan(radians(self.RAMP_ANGLE))

    @property
    def depth(self) -> float:
        """Full depth of an upright, excluding only the rear dovetail."""
        return self.bay_depth + self.BACKSTOP_DEPTH

    @property
    def row_shift(self) -> float:
        """Forward shift of each row from the one below."""
        return self.pitch_z * tan(radians(self.cant))

    @property
    def upright_width(self) -> float:
        return self.UPRIGHT_THICKNESS + 2 * self.LEDGE_PROTRUSION

    @property
    def width(self) -> float:
        return self.n_columns * self.pitch_x + self.upright_width

    @property
    def tail_length(self) -> float:
        return self.depth - self.BACKSTOP_DEPTH

    @property
    def brace_tail_length(self) -> float:
        return self.BRACE_HEIGHT - self.BRACE_CAP

    def upright_location(self, row: int, column: int) -> Location:
        return Pos(column * self.pitch_x, -row * self.row_shift, row * self.pitch_z)

    def brace_joint(self, column: int) -> Location:
        """Rear dovetail frame in the bottom row, sliding toward +Z, with the tail centered on the bay height."""
        origin = (column * self.pitch_x, self.depth, (self.bay_height - self.brace_tail_length) / 2)
        return Plane(origin, x_dir=(1, 0, 0), z_dir=(0, -1, 0)).location

    def make_upright(self) -> Part:
        """At the bottom row and first column."""
        top = self.pitch_z
        body = Box(self.UPRIGHT_THICKNESS, self.tail_length, top, align=(Align.CENTER, Align.MIN, Align.MIN))

        ledge_bottom = self.bay_height
        tip_z = (ledge_bottom + top) / 2
        ledge_profile = Polygon(
            (0, tip_z - EPSILON.get() / 2),
            (self.ramp_length, ledge_bottom),
            (self.depth, ledge_bottom),
            (self.depth, top),
            (self.ramp_length, top),
            (0, tip_z + EPSILON.get() / 2),
            align=None,
        )
        ledges = extrude(Plane.YZ * ledge_profile, self.upright_width / 2, both=True)

        # continues the body to the rear, clear of the socket stop below so only the tail sets the height
        backstop_width = self.UPRIGHT_THICKNESS + 2 * self.BACKSTOP_DEPTH * tan(radians(OVERHANG_ANGLE.get()))
        backstop_profile = Trapezoid(
            backstop_width, self.BACKSTOP_DEPTH, 90 - OVERHANG_ANGLE.get(), align=(Align.CENTER, Align.MIN)
        )
        backstop_z = CLEARANCE.get()
        backstop = Pos(0, self.depth, backstop_z) * extrude(
            Rot(0, 0, 180) * backstop_profile, ledge_bottom - backstop_z
        )

        upright = body + ledges + backstop
        upright += DovetailTail(self.DOVETAIL, self.tail_length)
        upright -= Pos(0, 0, top) * DovetailSocket(self.DOVETAIL, self.tail_length - self.row_shift)
        upright += self.brace_joint(0) * DovetailTail(self.DOVETAIL, self.brace_tail_length)
        return upright

    def make_base(self) -> Part:
        profile = Polygon(
            (0, 0),
            (0, -self.BASE_THICKNESS - self.depth * tan(radians(self.cant))),
            (self.depth, -self.BASE_THICKNESS),
            (self.depth, 0),
            align=None,
        )
        base = Pos(-self.upright_width / 2, 0, 0) * extrude(Plane.YZ * profile, self.width)
        for column in range(self.n_columns + 1):
            base -= Pos(column * self.pitch_x, 0, 0) * DovetailSocket(self.DOVETAIL, self.tail_length)
        return base

    def make_brace(self) -> Part:
        """At the bottom row. Drops onto the rear tails from above."""
        bottom = self.brace_joint(0).position.Z
        brace = Pos(-self.upright_width / 2, self.depth, bottom) * Box(
            self.width, self.BRACE_THICKNESS, self.BRACE_HEIGHT, align=Align.MIN
        )
        for column in range(self.n_columns + 1):
            brace -= self.brace_joint(column) * DovetailSocket(self.DOVETAIL, self.brace_tail_length)
        return brace

    def export_entries(self) -> list[ExportPart]:
        """All parts in the assembly, with print rotations only on the first of each."""
        UPRIGHT_COLOR = Color(0.7, 0.7, 0.7)
        BRACE_COLOR = Color(0.9, 0.5, 0.1)

        upright = self.make_upright()
        brace = self.make_brace()
        entries = [
            ExportPart("spicerack_base", self.make_base(), Color(0.3, 0.3, 0.3), Rot(-self.cant, 0, 0)),
            ExportPart("spicerack_upright", upright, UPRIGHT_COLOR, Rot(90, 0, 0)),  # front on the bed
            ExportPart("spicerack_brace", brace, BRACE_COLOR, Rot(-90, 0, 0)),  # rear on the bed
        ]
        for row in range(self.n_rows):
            for column in range(self.n_columns + 1):
                if (row, column) != (0, 0):
                    part = self.upright_location(row, column) * upright
                    entries.append(ExportPart(f"spicerack_upright_{row}_{column}", part, UPRIGHT_COLOR, None))
            if row > 0:
                part = self.upright_location(row, 0) * brace
                entries.append(ExportPart(f"spicerack_brace_{row}", part, BRACE_COLOR, None))
        return entries


if __name__ == "__main__":
    OUTPUT_DIR = Path(__file__).parent / "generated"

    with fab_config():
        entries = SpiceRack().export_entries()
    export_parts("spicerack_assembly", entries, OUTPUT_DIR)
