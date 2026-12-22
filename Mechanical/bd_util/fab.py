"""
Fabrication variables: settings shared by many features, like clearances and layer height, set for a block of code
instead of passed to every call.

Each variable is independent, and other modules can define their own with FabVar.

    with CLEARANCE(0.2), LAYER_HEIGHT(0.2):
        UsbCReceptacleHole()  # uses 0.2
        UsbCReceptacleHole(clearance=0)  # explicit argument, if allowed, wins
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Generic, Literal, TypeVar

T = TypeVar("T")

Fit = Literal["Close", "Normal", "Loose"]  # as in bd_warehouse


class FabVar(Generic[T]):
    """A ContextVar which is set by a with block (or decorator), and optionally validated.

    As with any ContextVar, new threads may start from the default.

    Args:
        name: for debugging, as in ContextVar
        default: value outside of any with block
        validate: returns whether a value is allowed, checked on the default, when set, and on explicit values
    """

    def __init__(self, name: str, *, default: T, validate: Callable[[T], bool] | None = None):
        self.name = name
        self._validate = validate
        self._var: ContextVar[T] = ContextVar(name, default=self._checked(default))

    def __repr__(self) -> str:
        return f"FabVar({self.name})"

    def _checked(self, value: T) -> T:
        if self._validate is not None and not self._validate(value):
            raise ValueError(f"invalid {self.name}: {value!r}")
        return value

    @contextmanager
    def __call__(self, value: T) -> Iterator[None]:
        """Sets the value within a with block. The innermost block wins."""
        token = self._var.set(self._checked(value))
        try:
            yield
        finally:
            self._var.reset(token)

    def get(self, explicit: T | None = None) -> T:
        """Returns explicit if it is not None, otherwise the current value.

        Unlike the ContextVar.get argument, explicit is an override and not a fallback.

        Classes should call this directly from their own methods (typically __init__), on behalf of themselves. This
        allows for values that depend on the calling class in the future.
        """
        return self._var.get() if explicit is None else self._checked(explicit)


CLEARANCE: FabVar[float] = FabVar("bd_util.clearance", default=0.0)
"""mm, per side, added to features that receive a mating part."""

PRESS_FIT_CLEARANCE: FabVar[float] = FabVar("bd_util.press_fit_clearance", default=0.0)
"""mm, per side, added to features that grip a mating part. Negative is an interference fit."""

LAYER_HEIGHT: FabVar[float] = FabVar("bd_util.layer_height", default=0.2, validate=lambda value: value > 0)

OVERHANG_ANGLE: FabVar[float] = FabVar("bd_util.overhang_angle", default=45.0, validate=lambda value: 0 < value < 90)
"""Steepest overhang printable without support, from the vertical (build direction)."""

FASTENER_FIT: FabVar[Fit] = FabVar(
    "bd_util.fastener_fit", default="Normal", validate=lambda value: value in ("Close", "Normal", "Loose")
)
"""Of fastener clearance holes. bd_warehouse doesn't read this, so pass it with fit=FASTENER_FIT.get()."""

EPSILON: FabVar[float] = FabVar("bd_util.epsilon", default=0.01, validate=lambda value: value > 0)
"""mm, numerical epsilon, interference between surfaces to avoid coplanar surfaces and other features that make OCC operations brittle."""
