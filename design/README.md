# Node graph design

How geometry and dynamics are meant to be laid out in a DynaLink graph. This is the
target design; the editor does not enforce it yet.

![node graph](node_graph.png)

- **Geometry** (green, outside the zone): stateless, no time integration, may contain iterative solves.
- **One column per geometry stream.** A stream's input, its solved state and its output stay on one line: geometry ops → `State` → DynaLink → `Output`.
- **Dashed wire = reference.** `State` reads the geometry above it as rest geometry through a read-only reference. The geometry is not re-evaluated every frame; editing it restarts the simulation.
- **TimeInc** (purple zone): stateful, time-integrated, cached per frame. `State` nodes live here and hold the solved geometry of every frame, so scrubbing back on the timeline reads the cache. `Dynamic input` gives a solver's initial state (frame 1 only), each `Solver` defines a single-step update.
- **DynaLink & substep** (capsule): runs N substeps per frame and calls each solver. A geometry stream leaves DynaLink at the port it entered.
- **Output** nodes sit outside the zone and read the current frame. **Merge** combines them.

## Regenerate the figure

```
python node_graph.py
```

Writes `node_graph.svg`, and `node_graph.png` (3x) with `rsvg-convert` or, without it,
PySide6's SVG renderer. Icons are plain SVG paths, so the exported files need no web fonts.
