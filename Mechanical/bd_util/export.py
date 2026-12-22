"""Export of finished parts, as STLs for printing and a STEP assembly."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from build123d import Color, Compound, Part, Rotation, export_step, export_stl


@dataclass(frozen=True)
class ExportPart:
    """
    Args:
        name: STL file name (without extension) and assembly label
        part: in global (assembly) coordinates
        color: in the assembly
        print_rotation: from global coordinates to the printing orientation. None doesn't generate an STL, e.g. where
            another export_parts call already does.
    """

    name: str
    part: Part
    color: Color
    print_rotation: Rotation | None


def export_parts(assembly_name: str, parts: Iterable[ExportPart], output_dir: Path) -> None:
    """Writes the parts to output_dir, as an STL each in printing orientation, and together as a STEP assembly."""
    parts = list(parts)
    names = [entry.name for entry in parts]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValueError(f"duplicate part names {duplicates}")
    output_dir.mkdir(parents=True, exist_ok=True)

    for entry in parts:
        if entry.print_rotation is None:
            continue
        path = output_dir / f"{entry.name}.stl"
        printable = entry.print_rotation * entry.part
        export_stl(printable, path)
        size = printable.bounding_box().size
        print(f"{path}: {size.X:.2f} x {size.Y:.2f} x {size.Z:.2f} mm, volume {entry.part.volume:.1f} mm^3")

    children = []
    for entry in parts:
        solids = entry.part.solids()
        for i, solid in enumerate(solids):
            # new object, since a part can only have one parent but may be in several assemblies
            child = Compound([solid])
            child.label = entry.name if len(solids) == 1 else f"{entry.name}_{i}"
            child.color = entry.color
            children.append(child)
    path = output_dir / f"{assembly_name}.step"
    export_step(Compound(label=assembly_name, children=children), path)
    print(f"{path}: {len(children)} parts")
