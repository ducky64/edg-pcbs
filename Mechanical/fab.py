"""Fabrication settings shared by the models in this folder."""

from contextlib import contextmanager

from bd_util.fab import CLEARANCE, FASTENER_FIT, LAYER_HEIGHT, OVERHANG_ANGLE, PRESS_FIT_CLEARANCE


@contextmanager
def fab_config():
    """Sets all the fabrication variables, as `with fab_config():` or as a decorator."""
    with (
        CLEARANCE(0.2),
        PRESS_FIT_CLEARANCE(0.0),
        LAYER_HEIGHT(0.2),
        OVERHANG_ANGLE(60.0),
        FASTENER_FIT("Normal"),
    ):
        yield
