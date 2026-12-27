Miscellaneous reusable parameterized generators and utilities for build123d, especially for (but not limited to) electronics enclosures.

As a pre v1.0 release, the API is not considered stable. You are encouraged to pin versions.

Includes:
- fab.py: contextvar-based global fabrication parameters (eg, tolerances, printing parameters)
- connector.py, control.py: cutouts for various board-mount components
- export.py: STEP assembly and STL export utilities
- fastener.py: parametric fastener generators, beyond what is available in bd_warehouse
- light_pipe.py: light pipe generator

Style notes:
- APIs follow bd_warehouse's conventions
- APIs prefer Sketches for 2d profiles, where it can generalize, instead of simpler constructs like a point for a hole.
- For contextvars in fab.py, generators provide both the explicit format (`__init__` args) as `Optional` and use the contextvar otherwise
  - Use of the contextvar format is recommended
  - Exception: EPSILON should not be an `__init__` arg
  - Contextvars are read during the construction operation, not during dataclass initialization
- Component library includes parameters (eg, dimensions) as classvar constants
- Board-mount components are defined with the component origin at the board surface, and local XY being the board surface.
  - Connectors are defined with the origin at the connector centerline (if symmetric) and on the mating edge of the component.
  - Connector mating surface is towards -Y, consistent with KiCad's conventions (in visual space).

Unit testing follows these guidelines:
- Functional behavioral testing: checks the geometry meets some functional requirement, eg:
  - Screw holes clear the screw
  - Mating parts do not overlap and are properly offset according to clearance parameters
  - Generators clear some reference geometry
- Parametric sweeps: test generation on common parameter ranges
  - Screws: including M2.5, M3, M10
  - If inexpensive, functional behavior testing is parametrically swept
  - At minimum, this checks resulting geometry for validity
- Assertions and validations are generally not tested
- Test coupons for human verification: one per generator, generates a STEP file and enforces diffs (by geometry with tolerance)
  - Screws: M3x8 
- Component generators only run coupon tests
