# Extension interfaces

These interfaces have examples and acceptance conditions. A provider must implement them before use. See [writing plugins](writing-plugins.md).

- [`ecad.board_outline`](../ops/ecad.board_outline.md) — Board outline and holes of a KiCad or IDF board file as a sketch.
- [`frame.member`](../ops/frame.member.md) — A structural member swept along a path, with its mass and end cut angles.
- [`route.pipe`](../ops/route.pipe.md) — A pipe along a polyline with circular bends at the corners.
