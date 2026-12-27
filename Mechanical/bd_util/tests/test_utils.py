from build123d import Align, Axis, Box, Part, Pos

from .utils import GeometryTestCase


class AssertFlushTest(GeometryTestCase):
    """A box resting on the top surface of a larger host, at Z=0."""

    SIZE = 10.0

    def setUp(self):
        super().setUp()
        self.face = (
            Box(self.SIZE, self.SIZE, 5, align=(Align.CENTER, Align.CENTER, Align.MIN)).faces().sort_by(Axis.Z)[0]
        )
        self.host = self._host_box(30, 10)

    @staticmethod
    def _host_box(size: float, depth: float) -> Part:
        """Square, extending down from the host surface."""
        return Box(size, size, depth, align=(Align.CENTER, Align.CENTER, Align.MAX))

    def test_on_face(self):
        self.assert_flush(self.face, self.host)

    def test_obstacle(self):
        host = self.host + Pos(2, 2, 0) * Box(1, 1, 1)
        with self.assertRaisesRegex(AssertionError, "obstructed"):
            self.assert_flush(self.face, host)

    def test_enclosing_too_small(self):
        depth = 3
        with self.assertRaisesRegex(AssertionError, "obstructed"):
            self.assert_flush(self.face.moved(Pos(0, 0, -depth)), self.host - self._host_box(self.SIZE - 0.2, depth))

    def test_smaller_hole(self):
        self.assert_flush(self.face, self.host - self._host_box(self.SIZE - 2, 10))

    def test_larger_hole(self):
        with self.assertRaisesRegex(AssertionError, "not supported"):
            self.assert_flush(self.face, self.host - self._host_box(self.SIZE + 2, 10))
