"""
Enclosure for the IoT knob PCB.

Origin at the PCB center, X across the width, Y along the length (+Y is "top"), Z up from the enclosure bottom.
Dimensions in mm, angles in degrees. Clearance enlarges receiving features (holes, cavities); parts are nominal.

Geometry depends on the fabrication variables, so generate parts within fab.fab_config().
"""

import warnings
from math import cos, degrees, radians, sin, sqrt, tan
from pathlib import Path

from build123d import (
    Align,
    BasePartObject,
    Box,
    BuildPart,
    CenterArc,
    Circle,
    Color,
    Compound,
    Cylinder,
    Hole,
    Location,
    Locations,
    Part,
    Plane,
    PolarLocations,
    Pos,
    Rectangle,
    RectangleRounded,
    Rot,
    Sketch,
    SlotArc,
    SlotCenterPoint,
    SlotOverall,
    export_step,
    export_stl,
    extrude,
    insert,
    loft,
    offset,
)
from bd_warehouse.fastener import ClearanceHole, CounterSunkScrew, HexNut, PanHeadScrew

from bd_util.connector import MolexKK254Hole, Pj_036Ah, UsbCReceptacleHole, JstShSideEntryHole
from bd_util.fab import CLEARANCE, EPSILON, FASTENER_FIT, OVERHANG_ANGLE, PRESS_FIT_CLEARANCE
from bd_util.fastener import CaptiveNutHole, KeyholeHole, PrintabilityBridge
from bd_util.light_pipe import (
    CrushRibs,
    DiffusionCone,
    Flange,
    LightPipe,
    LightPipeHole,
)
from fab import fab_config

# PCB definition
PCB_WIDTH = 24.0  # X
PCB_LENGTH = 70.0  # Y
PCB_RADIUS = 4.0
# (x, y, nut angle), with a nut flat facing the PCB corner
MOUNT_HOLES = [
    (-9.0, -32.0, 15.0),
    (-9.0, 32.0, -15.0),
    (9.0, -32.0, -15.0),
    (9.0, 32.0, 15.0),
]
POWER_X = 0.0  # USB or barrel jack, on -Y edge
FAN_HEADER_X = 0.0  # on +Y edge
QWIIC_Y = -17  # on +/-X edge
OPTICAL_SENSOR_HOLES = [(-8, -27), (8, -27)]
KNOB_Y = -7.0  # encoder shaft
LED_COUNT = 6  # around the knob
LED_RADIUS = 8.0  # placement around knob center
LED_START_ANGLE = 30.0
KNOB_HOLE_DIAMETER = 10.0  # also the knob cover diameter inside the hole

# Enclosure definition
WALL_THICKNESS = 1.4
BOSS_DIAMETER = 8.0  # clipped to the enclosure outline

# absolute Z
BOTTOM_BOSS_Z = 4.0  # also the PCB bottom
BOARD_TOP_Z = BOTTOM_BOSS_Z + 1.0  # bottom PCB
ENCLOSURE_SPLIT_Z = BOARD_TOP_Z
TOP_BOARD_TOP_Z = BOARD_TOP_Z + 5.0 + 1.0  # top PCB
ENCLOSURE_TOP_Z = TOP_BOARD_TOP_Z + 3.0 + WALL_THICKNESS  # outer surface

# top cover screws into captive nuts in the bottom
FASTENER_SIZE = "M2.5-0.45"


def board_outline() -> Sketch:
    """Exact PCB outline."""
    return RectangleRounded(PCB_WIDTH, PCB_LENGTH, PCB_RADIUS)


def wall_profile() -> tuple[Sketch, Sketch]:
    """Enclosure wall (inner, outer) surface outlines."""
    inner = offset(board_outline(), CLEARANCE.get())
    outer = offset(inner, WALL_THICKNESS)
    return inner, outer


LED_CIRCLE = CenterArc((-LED_RADIUS, 0), LED_RADIUS, 0, 360)  # in the LED-local frame


def led_locations() -> list[Location]:
    """At each LED on the top board, local +X radially outward from the knob."""
    return [
        Pos(0, KNOB_Y, TOP_BOARD_TOP_Z + CLEARANCE.get()) * location
        for location in PolarLocations(LED_RADIUS, LED_COUNT, start_angle=LED_START_ANGLE, rotate=True)
    ]


def make_light_pipe() -> LightPipe:
    """Origin at the LED on the board top, +X radially outward."""
    LED_SLOT_LENGTH = 4.0  # circumferential length, including rounds
    LED_SLOT_WIDTH = 2.0
    LIGHT_PIPE_BOARD_LENGTH = 4.0
    LIGHT_PIPE_BOARD_WIDTH = 2.0
    LED_CAVITY = 2.2
    LED_CAVITY_HEIGHT = 1.4
    FLANGE_EXTENSION = 1.0
    DIFFUSION_CONE_DIAMETER = 1.5
    LIGHT_PIPE_NUB_LENGTH = 0.4  # extension past the enclosure top

    # pipe top profile curved along the LED circle
    slot_arc_angle = degrees((LED_SLOT_LENGTH - LED_SLOT_WIDTH) / LED_RADIUS)  # centerline arc, excluding end rounds
    slot_arc = CenterArc((-LED_RADIUS, 0), LED_RADIUS, -slot_arc_angle / 2, slot_arc_angle)
    return LightPipe(
        top_profile=SlotArc(slot_arc, LED_SLOT_WIDTH),
        board_profile=Rot(0, 0, 90) * SlotOverall(LIGHT_PIPE_BOARD_LENGTH, LIGHT_PIPE_BOARD_WIDTH),
        height=ENCLOSURE_TOP_Z - TOP_BOARD_TOP_Z + LIGHT_PIPE_NUB_LENGTH - CLEARANCE.get(),
        wall_thickness=WALL_THICKNESS + LIGHT_PIPE_NUB_LENGTH,
        led_profile=Rectangle(LED_CAVITY, LED_CAVITY),
        led_height=LED_CAVITY_HEIGHT - CLEARANCE.get(),
        flange=Flange(FLANGE_EXTENSION, draft_angle=OVERHANG_ANGLE.get()),
        crush_ribs=CrushRibs(protrusion=0.20, along=[LED_CIRCLE]),  # at the slot ends
        diffusion_cone=DiffusionCone(DIFFUSION_CONE_DIAMETER),
        chamfer_length=LIGHT_PIPE_NUB_LENGTH,
    )


def cut_connectors(power_connector: type[BasePartObject] = UsbCReceptacleHole) -> None:
    """Cuts in the active BuildPart. Shared by both parts, since openings may span the split."""
    wall_x = PCB_WIDTH / 2  # approx inner wall surface
    wall_y = PCB_LENGTH / 2
    # -Y wall
    with Locations(Plane((POWER_X, -wall_y, BOARD_TOP_Z), x_dir=(-1, 0, 0), z_dir=(0, 1, 0))):
        power_connector()
    # +Y wall
    with Locations(Plane((FAN_HEADER_X, wall_y, BOARD_TOP_Z), x_dir=(1, 0, 0), z_dir=(0, -1, 0))):
        MolexKK254Hole(4)
    # +/-X walls
    for x, x_dir, z_dir in [
        (wall_x, (0, -1, 0), (-1, 0, 0)),
        (-wall_x, (0, 1, 0), (1, 0, 0)),
    ]:
        with Locations(Plane((x, QWIIC_Y, TOP_BOARD_TOP_Z), x_dir=x_dir, z_dir=z_dir)):
            JstShSideEntryHole(4)


def make_bottom() -> Part:
    NUT = HexNut(size=FASTENER_SIZE, fastener_type="iso4032")

    KEYHOLES = [(0.0, -12.7), (0.0, 12.7)]
    KEYHOLE_ANGLES = [-90, 90]  # as seen from below
    KEYHOLE_SCREW = PanHeadScrew(size="M3-0.5", length=10, fastener_type="iso1580")  # length doesn't affect holes

    inner, outer = wall_profile()
    footprint = extrude(outer, amount=ENCLOSURE_SPLIT_Z)
    tray = footprint - Pos(0, 0, WALL_THICKNESS) * extrude(inner, amount=ENCLOSURE_SPLIT_Z)

    boss = Cylinder(BOSS_DIAMETER / 2, BOTTOM_BOSS_Z, align=(Align.CENTER, Align.CENTER, Align.MIN))
    for x, y, _ in MOUNT_HOLES + [(0.0, 0.0, 0.0)]:
        tray += (Pos(x, y, 0) * boss) & footprint

    with BuildPart() as builder:
        insert(tray)
        # the bottom face plane is flipped, so negate the rotation to give the nut angle as seen from above
        for x, y, angle in MOUNT_HOLES:
            with Locations(Plane((x, y, 0), x_dir=(1, 0, 0), z_dir=(0, 0, -1))):
                CaptiveNutHole(
                    NUT,
                    bridge=PrintabilityBridge(),
                    rotation=(0, 0, -angle),
                )
        with Locations(*[Plane((x, y, 0), x_dir=(1, 0, 0), z_dir=(0, 0, -1)) for x, y in KEYHOLES]):
            KeyholeHole(KEYHOLE_SCREW, angles=KEYHOLE_ANGLES)
        cut_connectors()
    return builder.part


def make_top(light_pipe: LightPipe, power_connector: type[BasePartObject] = UsbCReceptacleHole) -> Part:
    """With Pj_036Ah, the jack body is taller than the enclosure, so it opens a window in the top surface."""
    SCREW = CounterSunkScrew(size=FASTENER_SIZE, length=16, fastener_type="iso7046")  # length doesn't affect holes
    OPTICAL_HOLE_DIAMETER = 4.0

    interior_top = ENCLOSURE_TOP_Z - WALL_THICKNESS

    cover_height = ENCLOSURE_TOP_Z - ENCLOSURE_SPLIT_Z
    inner, outer = wall_profile()
    footprint = Pos(0, 0, ENCLOSURE_SPLIT_Z) * extrude(outer, amount=cover_height)
    cover = footprint - Pos(0, 0, ENCLOSURE_SPLIT_Z - EPSILON.get()) * extrude(
        inner, amount=interior_top - ENCLOSURE_SPLIT_Z + EPSILON.get()
    )

    # shelf only spans the outer section, to avoid colliding with internal components
    corner = outer.bounding_box().max
    shelf_height = interior_top - TOP_BOARD_TOP_Z + EPSILON.get()
    for x, y, _ in MOUNT_HOLES:
        cx, cy = (corner.X if x > 0 else -corner.X), (corner.Y if y > 0 else -corner.Y)
        shelf = Pos(min(x, cx), min(y, cy), TOP_BOARD_TOP_Z) * Box(
            abs(cx - x), abs(cy - y), shelf_height, align=Align.MIN
        )
        cover += shelf & footprint

    with BuildPart() as builder:
        insert(cover)

        with Locations(Pos(0, KNOB_Y, ENCLOSURE_TOP_Z + EPSILON.get())):
            Hole(KNOB_HOLE_DIAMETER / 2 + CLEARANCE.get())

        with Locations(*[Pos(x, y, ENCLOSURE_TOP_Z) for x, y, _ in MOUNT_HOLES]):
            ClearanceHole(SCREW, fit=FASTENER_FIT.get(), counter_sunk=True)
        with Locations(*led_locations()):
            LightPipeHole(light_pipe)
        for x, y in OPTICAL_SENSOR_HOLES:
            with Locations(Pos(x, y, ENCLOSURE_TOP_Z + EPSILON.get())):
                Hole(OPTICAL_HOLE_DIAMETER / 2)
        cut_connectors(power_connector)
    return builder.part


def make_light_pipe_tree(light_pipe: LightPipe) -> Part:
    """Light pipes joined into one piece by bridging bars."""
    BRIDGE_WIDTH = 0.8  # narrow, limiting crosstalk
    BRIDGE_THICKNESS = 1.0

    locations = led_locations()
    # local +Y is counterclockwise around the knob
    cw_tip, ccw_tip = sorted(
        light_pipe.top_profile.outer_wire().intersect(LED_CIRCLE).vertices(),
        key=lambda v: v.Y,
    )
    bars = []
    for start, end in zip(locations, locations[1:] + locations[:1]):
        a = (start * Pos(ccw_tip.center())).position
        b = (end * Pos(cw_tip.center())).position
        z = start.position.Z + light_pipe.loft_height  # bar top, at the wall inner surface
        bar_plan = SlotCenterPoint(((a.X + b.X) / 2, (a.Y + b.Y) / 2), (b.X, b.Y), BRIDGE_WIDTH)
        bars.append(extrude(Pos(0, 0, z) * bar_plan, BRIDGE_THICKNESS, dir=(0, 0, -1)))
    return light_pipe.array(locations, *bars)


def make_knob_cover() -> Part:
    """Knob cover that lightly press fits onto the encoder shaft, in global coordinates.
    """
    ENCODER_GRIP_DIAMETER = 6.0
    ENCODER_SWITCH_TRAVEL = 1.5

    KNOB_OFFSET = 4.0  # top PCB top to the knob cover bottom
    KNOB_HEIGHT = 8.0  # cover top, past the enclosure top
    KNOB_DIAMETER = 12.0  # cone base
    KNOB_DRAFT = 10.0  # degrees, cone taper, from the Z axis
    # enclosure top to the cone base, so pushing doesn't bottom out
    KNOB_GAP = ENCODER_SWITCH_TRAVEL + CLEARANCE.get() * 2
    KNOB_BORE_HEIGHT = 4.0  # depth of the bore, past the enclosure top
    KNOB_GRIP_LENGTH = 3.0  # top part of the inner bore that grips the encoder shaft
    # circular-arc flutes along the cone, scaled with the local diameter (constant angular pitch); 0 count disables
    KNOB_FLUTE_COUNT = 12
    KNOB_FLUTE_WIDTH = 2.5  # opening chord between the flute lips, at the cone base
    KNOB_FLUTE_ANGLE = 60.0  # degrees, flute wall to the chord at the lips: 90 is a semicircle, smaller is shallower

    bottom_z = TOP_BOARD_TOP_Z + KNOB_OFFSET
    cone_z = ENCLOSURE_TOP_Z + KNOB_GAP
    bore_z = ENCLOSURE_TOP_Z + KNOB_BORE_HEIGHT
    grip_z = bore_z - KNOB_GRIP_LENGTH
    top_z = ENCLOSURE_TOP_Z + KNOB_HEIGHT
    top_diameter = KNOB_DIAMETER - 2 * (top_z - cone_z) * tan(radians(KNOB_DRAFT))

    if KNOB_FLUTE_COUNT > 0:
        if not 0 < KNOB_FLUTE_ANGLE <= 90:
            raise ValueError(f"flute angle {KNOB_FLUTE_ANGLE} must be within (0, 90]")
        flute_pitch = KNOB_DIAMETER * sin(radians(180 / KNOB_FLUTE_COUNT))  # chord between adjacent flute centers
        if not KNOB_FLUTE_WIDTH < flute_pitch:
            raise ValueError(f"flute width {KNOB_FLUTE_WIDTH} must be less than the flute pitch {flute_pitch:.3f}")

    def cone_profile(diameter: float):
        profile = Circle(diameter / 2)
        if KNOB_FLUTE_COUNT > 0:
            half_width = KNOB_FLUTE_WIDTH / 2 * diameter / KNOB_DIAMETER
            flute_radius = half_width / sin(radians(KNOB_FLUTE_ANGLE))
            # flute circle through both lips on the knob circle, center outward of the chord
            center_radius = sqrt((diameter / 2) ** 2 - half_width**2) + flute_radius * cos(radians(KNOB_FLUTE_ANGLE))
            profile -= PolarLocations(center_radius, KNOB_FLUTE_COUNT) * Circle(flute_radius)
        return profile

    cover = Pos(0, 0, bottom_z) * extrude(Circle(KNOB_HOLE_DIAMETER / 2), cone_z - bottom_z + EPSILON.get())
    cover += loft([Pos(0, 0, cone_z) * cone_profile(KNOB_DIAMETER), Pos(0, 0, top_z) * cone_profile(top_diameter)])

    # bore from the bottom
    round_profile = Circle(ENCODER_GRIP_DIAMETER / 2 + CLEARANCE.get())
    cover -= Pos(0, 0, bottom_z - EPSILON.get()) * extrude(round_profile, grip_z - bottom_z + EPSILON.get())
    grip_profile = Circle(ENCODER_GRIP_DIAMETER / 2 + PRESS_FIT_CLEARANCE.get())
    cover -= Pos(0, 0, bottom_z) * extrude(grip_profile, bore_z - bottom_z)

    return Pos(0, KNOB_Y, 0) * cover


if __name__ == "__main__":
    OUTPUT_DIR = Path(__file__).parent / "generated"
    OUTPUT_DIR.mkdir(exist_ok=True)
    with fab_config():
        light_pipe = make_light_pipe()
        bottom = make_bottom()
        top = make_top(light_pipe)
        top_barrel = make_top(light_pipe, power_connector=Pj_036Ah)
        light_pipes = make_light_pipe_tree(light_pipe)
        knob_cover = make_knob_cover()

    # (name, part in global coordinates, print rotation, assembly color)
    parts = [
        ("iotknob_bottom", bottom, Rot(0, 0, 0), Color(0.3, 0.3, 0.3)),
        ("iotknob_top", top, Rot(180, 0, 0), Color(0.7, 0.7, 0.7)),
        ("iotknob_top_barrel", top_barrel, Rot(180, 0, 0), Color(0.7, 0.7, 0.7)),
        ("iotknob_lightpipes", light_pipes, Rot(180, 0, 0), Color(0.1, 0.4, 1.0, 0.5)),
        ("iotknob_knob_cover", knob_cover, Rot(180, 0, 0), Color(0.9, 0.5, 0.1)),  # cap on the bed
    ]

    # STLs in printing orientation
    for name, part, rotation, _ in parts:
        path = OUTPUT_DIR / f"{name}.stl"
        printable = rotation * part
        export_stl(printable, path)
        bbox = printable.bounding_box()
        print(f"{path}: {bbox.size.X:.2f} x {bbox.size.Y:.2f} x {bbox.size.Z:.2f} mm, volume {part.volume:.1f} mm^3")

    # assemblies in global coordinates, each with one of the top variations
    for assembly_name, excluded in [
        ("iotknob_assembly", "iotknob_top_barrel"),
        ("iotknob_barrel_assembly", "iotknob_top"),
    ]:
        assembly_children = []
        for name, part, _, color in parts:
            if name == excluded:
                continue
            for i, solid in enumerate(part.solids()):
                child = Compound([solid])
                child.label = name if len(part.solids()) == 1 else f"{name}_{i}"
                child.color = color
                assembly_children.append(child)
        assembly = Compound(label=assembly_name, children=assembly_children)
        path = OUTPUT_DIR / f"{assembly_name}.step"
        export_step(assembly, path)
        print(f"{path}: {len(assembly_children)} parts")
