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

from build123d import (
    Align,
    Axis,
    Box,
    Color,
    Location,
    Part,
    Plane,
    Polygon,
    Pos,
    Rectangle,
    Rot,
    Sketch,
    Text,
    Trapezoid,
    Vector,
    chamfer,
    extrude,
    mirror,
)

from bd_util.dovetail import DovetailProfile, DovetailSocket, DovetailTail
from bd_util.export import ExportPart, export_parts
from bd_util.fab import CLEARANCE, EPSILON, OVERHANG_ANGLE
from fab import fab_config

UPRIGHT_DOVETAIL_CLEARANCE = 0.05  # tighter than the general clearance, for a snug sliding fit

VERSION = "v0.4"  # debossed on parts, update on geometry changes
VERSION_FONT = "singleline"  # bundled with build123d, so independent of system fonts
VERSION_FONT_SIZE = 6.0
VERSION_STROKE = 0.4
VERSION_DEPTH = 0.4


def version_cutter() -> Part:
    """Centered at the origin on the part surface, reading along +X as seen from +Z, and cutting toward -Z."""
    text = Text(
        VERSION,
        VERSION_FONT_SIZE,
        font=VERSION_FONT,
        single_line_width=VERSION_STROKE,
        align=(Align.CENTER, Align.CENTER),
    )
    return Pos(0, 0, EPSILON.get()) * extrude(text, VERSION_DEPTH + EPSILON.get(), dir=(0, 0, -1))


@dataclass(frozen=True)
class SpiceRack:
    """
    Args:
        bay_width: between uprights, including clearance around the item
        bay_height: from a ledge to the underside of the ledge above, including clearance
        bay_depth: from the front to the backstop, including the ledge chamfer
        cant: raises the front, with each row shifted forward to stack vertically
        n_columns: in each base plate and brace
        n_modules: base plates across the assembly, each with a brace per row, sharing the uprights between them
    """

    bay_width: float = 45.0  # exact, including any clearancing
    bay_height: float = 45.0  # exact, including any clearancing
    bay_depth: float = 60.0
    cant: float = 15.0
    n_rows: int = 2
    n_columns: int = 2
    n_modules: int = 2

    UPRIGHT_THICKNESS = 4.0
    LEDGE_THICKNESS = 4.0
    LEDGE_PROTRUSION = 8.0  # from each side of the upright
    FRONT_CHAMFER = 1.0  # of the ledge top and bottom, and upright sides
    BACKSTOP_DEPTH = 2.0  # also the socket stop length
    BASE_THICKNESS = 4.0  # at the rear
    JOINT_WIDTH = UPRIGHT_THICKNESS + 2 * 4.0  # overlap of adjacent base plates and braces, around the shared upright
    JOINT_FINGERS = 2  # dovetail tails on each base plate
    JOINT_ANGLE = 15.0  # finger flare, from the X axis
    BRACE_HEIGHT = 10.0
    BRACE_THICKNESS = 4.0
    BRACE_CAP = 2.0  # closed top of the brace sockets, also the height of the stop under the brace
    # fixed across variants, so joints stay compatible
    DOVETAIL = DovetailProfile(neck_width=UPRIGHT_THICKNESS, tail_width=UPRIGHT_THICKNESS + LEDGE_THICKNESS, depth=LEDGE_THICKNESS / 2)

    @property
    def pitch_x(self) -> float:
        return self.bay_width + self.UPRIGHT_THICKNESS

    @property
    def pitch_z(self) -> float:
        return self.bay_height + self.LEDGE_THICKNESS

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
    def module_pitch(self) -> float:
        return self.n_columns * self.pitch_x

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

    def cutout_sketch(self, bay_size: float) -> Sketch:
        """Hexagon to save material in a wall of a bay, centered, with the bay depth along X and bay_size along Y.

        Corners are toward the front and rear, sloped to print without support when standing on the front.
        """
        cutout_x = self.depth / 2 - 1.5 * self.LEDGE_PROTRUSION
        cutout_y = bay_size / 2 - self.LEDGE_PROTRUSION
        flat_x = cutout_x - cutout_y / tan(radians(OVERHANG_ANGLE.get()))
        return Polygon(
            (cutout_x, 0),
            (flat_x, cutout_y),
            (-flat_x, cutout_y),
            (-cutout_x, 0),
            (-flat_x, -cutout_y),
            (flat_x, -cutout_y),
            align=None,
        )

    def make_upright(self) -> Part:
        """At the bottom row and first column."""
        top = self.pitch_z
        body = Box(self.UPRIGHT_THICKNESS, self.tail_length, top, align=(Align.CENTER, Align.MIN, Align.MIN))
        body += DovetailTail(self.DOVETAIL, self.tail_length)

        # sized at the body edge, continuing along the same plane through the wider tail
        epsilon = EPSILON.get()
        chamfer_x = self.UPRIGHT_THICKNESS / 2 - self.FRONT_CHAMFER
        cut_size = self.DOVETAIL.tail_width / 2 - chamfer_x + epsilon
        cut_profile = Pos(chamfer_x, 0) * Polygon(
            (-epsilon, -epsilon), (cut_size, -epsilon), (cut_size, cut_size), align=None
        )
        cut = Pos(0, 0, -self.DOVETAIL.depth - epsilon) * extrude(cut_profile, top + self.DOVETAIL.depth + 2 * epsilon)
        body -= cut + mirror(cut, Plane.YZ)

        cutout = extrude(Plane.YZ * self.cutout_sketch(self.bay_height), self.UPRIGHT_THICKNESS, both=True)
        body -= Pos(0, self.depth / 2, self.bay_height / 2) * cutout

        ledge_bottom = self.bay_height
        ledges = Pos(0, 0, ledge_bottom) * Box(
            self.upright_width, self.depth, self.LEDGE_THICKNESS, align=(Align.CENTER, Align.MIN, Align.MIN)
        )
        ledges = chamfer(ledges.edges().filter_by(Axis.X).group_by(Axis.Y)[0], self.FRONT_CHAMFER)

        # continues the body to the rear, clear of the socket stop below so only the tail sets the height
        backstop_width = self.UPRIGHT_THICKNESS + 2 * self.BACKSTOP_DEPTH * tan(radians(OVERHANG_ANGLE.get()))
        backstop_profile = Trapezoid(
            backstop_width, self.BACKSTOP_DEPTH, 90 - OVERHANG_ANGLE.get(), align=(Align.CENTER, Align.MIN)
        )
        backstop = Pos(0, self.depth, 0) * extrude(Rot(0, 0, 180) * backstop_profile, ledge_bottom)

        upright = body + ledges + backstop
        with CLEARANCE(UPRIGHT_DOVETAIL_CLEARANCE):
            upright -= Pos(0, 0, top) * DovetailSocket(self.DOVETAIL, self.tail_length - self.row_shift)
        upright += self.brace_joint(0) * DovetailTail(self.DOVETAIL, self.brace_tail_length)
        # as deep as the brace, since the brace socket is open over the tail
        upright += Pos(0, self.depth, self.brace_joint(0).position.Z) * Box(
            self.UPRIGHT_THICKNESS, self.BRACE_THICKNESS, self.BRACE_CAP, align=(Align.CENTER, Align.MIN, Align.MAX)
        )

        # reads upward on the rear face, between the brace and the ledge
        brace_top = self.brace_joint(0).position.Z + self.BRACE_HEIGHT
        version_plane = Plane((0, self.depth, (brace_top + ledge_bottom) / 2), x_dir=(0, 0, 1), z_dir=(0, 1, 0))
        upright -= version_plane * version_cutter()
        return upright

    def make_base(self) -> Part:
        """At the first module. Joins the next by dropping straight down, perpendicular to the underside.

        At each seam, the left plate has the tails, and the right plate has the sockets with all the clearance.
        The plates otherwise meet exactly.
        """
        length = self.depth / (2 * self.JOINT_FINGERS + 1)  # same for tails, gaps, and front/rear edges
        flare = self.JOINT_WIDTH * tan(radians(self.JOINT_ANGLE))
        joint = DovetailProfile(neck_width=length - flare, tail_width=length + flare, depth=self.JOINT_WIDTH)

        # relative to a seam at X=0
        neck = Pos(-self.JOINT_WIDTH / 2, 0)
        tail_locations = [neck * Pos(0, (2 * i + 1.5) * length) * Rot(0, 0, 90) for i in range(self.JOINT_FINGERS)]
        # part of the right plate that reaches between the tails
        between_tails = neck * Pos(0, self.depth / 2) * Rectangle(
            self.JOINT_WIDTH / 2, 2 * (self.JOINT_FINGERS - 1) * length, align=(Align.MIN, Align.CENTER)
        )
        next_seam = Pos(self.module_pitch, 0)

        # oversized along Y, since it is extruded at the cant angle
        plan = Rectangle(self.module_pitch, 4 * self.depth, align=(Align.MIN, Align.CENTER))
        plan += between_tails
        plan -= [location * joint.socket_sketch() for location in tail_locations]
        plan -= next_seam * between_tails
        plan += [next_seam * location * joint.tail_sketch() for location in tail_locations]
        cutout = Rot(0, 0, 90) * self.cutout_sketch(self.bay_width)
        plan -= [Pos((column + 0.5) * self.pitch_x, self.depth / 2) * cutout for column in range(self.n_columns)]

        front_thickness = self.BASE_THICKNESS + self.depth * tan(radians(self.cant))
        profile = Polygon(
            (0, 0),
            (0, -front_thickness),
            (self.depth, -self.BASE_THICKNESS),
            (self.depth, 0),
            align=None,
        )
        base = Pos(-self.JOINT_WIDTH / 2, 0, 0) * extrude(Plane.YZ * profile, self.module_pitch + self.JOINT_WIDTH)
        up = Vector(0, 0, 1).rotate(Axis.X, self.cant)
        base &= extrude(plan, 2 * front_thickness, dir=up, both=True)

        with CLEARANCE(UPRIGHT_DOVETAIL_CLEARANCE):
            for column in range(self.n_columns + 1):
                base -= Pos(column * self.pitch_x, 0, 0) * DovetailSocket(self.DOVETAIL, self.tail_length)

        # on the underside of the first bay, between the front edge and the cutout
        cutout_front = self.depth / 2 - cutout.bounding_box().max.Y
        underside = Plane((self.pitch_x / 2, 0, -front_thickness), x_dir=(1, 0, 0), z_dir=-up)
        base -= underside * Pos(0, -cutout_front / 2) * version_cutter()
        return base

    def make_brace(self) -> Part:
        """At the bottom row and first module. Drops onto the rear tails from above, sharing the tail at each end with
        the next brace: the left end is on the upper half, over the right end of the previous brace."""
        brace = Pos(-self.JOINT_WIDTH / 2, 0, 0) * Box(
            self.module_pitch + self.JOINT_WIDTH, self.BRACE_THICKNESS, self.BRACE_HEIGHT, align=Align.MIN
        )

        # space for the end of the adjacent brace, with half the clearance on each edge
        split_box = Box(
            self.JOINT_WIDTH + CLEARANCE.get(),
            self.BRACE_THICKNESS + 2 * EPSILON.get(),
            self.BRACE_HEIGHT + CLEARANCE.get(),
        )
        split_y = self.BRACE_THICKNESS / 2
        split_z = self.brace_tail_length / 2
        brace -= Pos(0, split_y, split_z - self.BRACE_HEIGHT / 2) * split_box
        brace -= Pos(self.module_pitch, split_y, split_z + self.BRACE_HEIGHT / 2) * split_box

        brace = Pos(0, self.depth, self.brace_joint(0).position.Z) * brace
        for column in range(self.n_columns + 1):
            with CLEARANCE(UPRIGHT_DOVETAIL_CLEARANCE):
                brace -= self.brace_joint(column) * DovetailSocket(self.DOVETAIL, self.brace_tail_length)

        # on the rear face, centered in the first bay
        version_position = (
            self.pitch_x / 2,
            self.depth + self.BRACE_THICKNESS,
            self.brace_joint(0).position.Z + self.BRACE_HEIGHT / 2,
        )
        brace -= Plane(version_position, x_dir=(-1, 0, 0), z_dir=(0, 1, 0)) * version_cutter()
        return brace

    def export_entries(self) -> list[ExportPart]:
        """All parts in the assembly, with print rotations only on the first of each."""
        BASE_COLOR = Color(0.3, 0.3, 0.3)
        UPRIGHT_COLOR = Color(0.7, 0.7, 0.7)
        BRACE_COLOR = Color(0.9, 0.5, 0.1)

        upright = self.make_upright()
        base = self.make_base()
        brace = self.make_brace()
        entries = [
            ExportPart("spicerack_base", base, BASE_COLOR, Rot(-self.cant, 0, 0)),
            ExportPart("spicerack_upright", upright, UPRIGHT_COLOR, Rot(90, 0, 0)),  # front on the bed
            ExportPart("spicerack_brace", brace, BRACE_COLOR, Rot(-90, 0, 0)),  # rear on the bed
        ]
        for row in range(self.n_rows):
            for column in range(self.n_modules * self.n_columns + 1):
                if (row, column) != (0, 0):
                    part = self.upright_location(row, column) * upright
                    entries.append(ExportPart(f"spicerack_upright_{row}_{column}", part, UPRIGHT_COLOR, None))
            for module in range(self.n_modules):
                if (row, module) != (0, 0):
                    part = self.upright_location(row, module * self.n_columns) * brace
                    entries.append(ExportPart(f"spicerack_brace_{row}_{module}", part, BRACE_COLOR, None))
        for module in range(1, self.n_modules):
            part = Pos(module * self.module_pitch, 0, 0) * base
            entries.append(ExportPart(f"spicerack_base_{module}", part, BASE_COLOR, None))
        return entries


if __name__ == "__main__":
    OUTPUT_DIR = Path(__file__).parent / "generated"

    with fab_config():
        entries = SpiceRack().export_entries()
    export_parts("spicerack_assembly", entries, OUTPUT_DIR)
