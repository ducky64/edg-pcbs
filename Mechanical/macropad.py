"""
Enclosure for the 3x4 macropad PCB: a keyswitch plate above the board, and a frame with captive nuts below it.

Origin at the KiCad drill / place origin (also the top left keyswitch) on the PCB top surface, X right, Y up (negated
from KiCad), Z up.
Dimensions in mm, angles in degrees. Clearance enlarges receiving features (holes, cavities); parts are nominal.

Geometry depends on the fabrication variables, so generate parts within fab.fab_config().
"""

from pathlib import Path

from build123d import (
    Align,
    Box,
    BuildPart,
    Color,
    Cylinder,
    Locations,
    Mode,
    Part,
    Plane,
    Pos,
    RectangleRounded,
    Rot,
    Sketch,
    extrude,
    insert,
)
from bd_warehouse.fastener import ClearanceHole, CounterSunkScrew, HexNut

from bd_util.connector import PinHeaderHole, UsbCReceptacleHole
from bd_util.control import MxKeyswitchHole, Pec11sHole
from bd_util.export import ExportPart, export_parts
from bd_util.fab import CLEARANCE, EPSILON, FASTENER_FIT
from bd_util.fastener import CaptiveNutHole, PrintabilityBridge
from fab import fab_config

# PCB definition
PCB_LEFT, PCB_RIGHT = -13.0, 51.1  # X
PCB_BOTTOM, PCB_TOP = -70.15, 33.0  # Y
PCB_RADIUS = 3.0
PCB_THICKNESS = 1.0
# (x, y, nut angle), with a nut flat facing the PCB corner
MOUNT_HOLES = [
    (-10.0, -67.15, 15.0),
    (-10.0, 30.0, -15.0),
    (48.1, -67.15, -15.0),
    (48.1, 30.0, 15.0),
]
KEYSWITCHES = [(x, y) for y in (0.0, -19.05, -38.1, -57.15) for x in (0.0, 19.05, 38.1)]
ENCODER = (38.1, 19.05)
HEADER = (20.01, 30.0)  # center of the 1x4 programming header, pins along X
USB_X = 0.0  # on +Y edge

# absolute Z
PLATE_TOP_Z = MxKeyswitchHole.LIP_HEIGHT
FRAME_TOP_Z = -PCB_THICKNESS
FRAME_BOTTOM_Z = FRAME_TOP_Z - 3.0  # clears the bottom components

# plate screws into captive nuts in the frame, recessed into the plate so the tip ends just within the nut
FASTENER_SIZE = "M2.5-0.45"
SCREW_LENGTH = 6  # including the head
SCREW = CounterSunkScrew(size=FASTENER_SIZE, length=SCREW_LENGTH, fastener_type="iso7046")


def board_outline() -> Sketch:
    """Exact PCB outline, also the outline of both parts."""
    center = Pos((PCB_LEFT + PCB_RIGHT) / 2, (PCB_BOTTOM + PCB_TOP) / 2)
    return center * RectangleRounded(PCB_RIGHT - PCB_LEFT, PCB_TOP - PCB_BOTTOM, PCB_RADIUS)


def box_between(x: tuple[float, float], y: tuple[float, float], z: tuple[float, float]) -> Part:
    """Box from (min, max) coordinates."""
    return Pos(x[0], y[0], z[0]) * Box(x[1] - x[0], y[1] - y[0], z[1] - z[0], align=Align.MIN)


def make_plate() -> Part:
    """Rests on the board, except over the components along the top."""
    SKIN_THICKNESS = 1.5  # over the cavity
    CAVITY_X = (-9.0, 47.1)
    CAVITY_Y = (9.2, 31.6)
    BOSS_DIAMETER = 6.0  # from the mounting hole to the outline

    # full nut engagement less CLEARANCE, so the screw doesn't protrude from the frame bottom
    screw_top_z = FRAME_BOTTOM_Z + CLEARANCE.get() + SCREW_LENGTH
    recess_radius = SCREW.screw_data["dk"] / 2 + CLEARANCE.get()

    cavity_z = (-EPSILON.get(), PLATE_TOP_Z - SKIN_THICKNESS)
    footprint = extrude(board_outline(), PLATE_TOP_Z)
    cavity = box_between(CAVITY_X, CAVITY_Y, cavity_z)
    boss = Cylinder(BOSS_DIAMETER / 2, PLATE_TOP_Z, align=(Align.CENTER, Align.CENTER, Align.MIN))
    plate = footprint - cavity
    for x, y, _ in MOUNT_HOLES:
        plate += (Pos(x, y, 0) * boss) & footprint

    with BuildPart() as builder:
        insert(plate)
        with Locations(*KEYSWITCHES):
            MxKeyswitchHole()
        with Locations(ENCODER):
            Pec11sHole()
        with Locations(HEADER):
            PinHeaderHole(4)
        with Locations(Pos(USB_X, PCB_TOP, 0) * Rot(0, 0, 180)):
            UsbCReceptacleHole()
        with Locations(*[Pos(x, y, screw_top_z) for x, y, _ in MOUNT_HOLES]):
            ClearanceHole(SCREW, fit=FASTENER_FIT.get(), counter_sunk=True)
            Cylinder(
                recess_radius,
                PLATE_TOP_Z - screw_top_z + EPSILON.get(),
                align=(Align.CENTER, Align.CENTER, Align.MIN),
                mode=Mode.SUBTRACT,
            )
    return builder.part


def make_frame() -> Part:
    """Along the left, bottom, and right edges, since there are components along the top edge."""
    NUT = HexNut(size=FASTENER_SIZE, fastener_type="iso4032")

    FRAME_WIDTH = 4.0  # from the PCB edge, clear of the bottom components
    BOSS_DIAMETER = 8.0  # larger for nut pocket

    height = FRAME_TOP_Z - FRAME_BOTTOM_Z
    footprint = Pos(0, 0, FRAME_BOTTOM_Z) * extrude(board_outline(), height)
    frame = footprint - box_between(
        (PCB_LEFT + FRAME_WIDTH, PCB_RIGHT - FRAME_WIDTH),
        (PCB_BOTTOM + FRAME_WIDTH, PCB_TOP + EPSILON.get()),
        (FRAME_BOTTOM_Z - EPSILON.get(), FRAME_TOP_Z + EPSILON.get()),
    )
    boss = Cylinder(BOSS_DIAMETER / 2, height, align=(Align.CENTER, Align.CENTER, Align.MIN))
    for x, y, _ in MOUNT_HOLES:
        frame += (Pos(x, y, FRAME_BOTTOM_Z) * boss) & footprint

    with BuildPart() as builder:
        insert(frame)
        # the bottom face plane is flipped, so negate the rotation to give the nut angle as seen from above
        for x, y, angle in MOUNT_HOLES:
            with Locations(Plane((x, y, FRAME_BOTTOM_Z), x_dir=(1, 0, 0), z_dir=(0, 0, -1))):
                CaptiveNutHole(NUT, bridge=PrintabilityBridge(), rotation=(0, 0, -angle))
    return builder.part


if __name__ == "__main__":
    OUTPUT_DIR = Path(__file__).parent / "generated"

    with fab_config():
        plate = make_plate()
        frame = make_frame()

    export_parts(
        "macropad_assembly",
        [
            ExportPart("macropad_plate", plate, Color(0.7, 0.7, 0.7), Rot(180, 0, 0)),
            ExportPart("macropad_frame", frame, Color(0.3, 0.3, 0.3), Rot(180, 0, 0)),
        ],
        OUTPUT_DIR,
    )
