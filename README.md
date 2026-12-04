# DynaLink UI

A schema-driven node editor and viewport shell for GPU compute engines, built on
PySide6 and NodeGraphQt. The editor knows no node by itself: node types, ports,
parameters and colours come from a schema JSON, and every graph edit is mirrored
into a backend through one small interface. Plug in any engine (LuisaCompute,
CUDA, CPU, ...) by implementing that interface.

## Run

```powershell
python -m venv .venv
.venv\Scripts\pip install -e .[test]
.venv\Scripts\python -m dynalink_ui.app
.venv\Scripts\python -m pytest tests -q
```

The bundled `MockCppBackend` evaluates without a GPU: geometry nodes report
vertex counts, and `comp.*` nodes return an animated test image.

## Input / output interface

`dynalink_ui.bridge.BackendBridge` is the whole contract.

**Input (editor → engine)** — called on the UI thread as the user edits:

| Method | When |
| --- | --- |
| `create_node(node_id, node_type)` / `delete_node(node_id)` | node added / removed |
| `connect(src, src_port, dst, dst_port)` / `disconnect(...)` | wire added / removed; return `False` to reject |
| `set_param(node_id, name, value)` | parameter changed (value normalized to int / float / bool / str / float3) |
| `set_display_node(node_id)` | display flag moved |
| `set_node_bypass(node_id, bypassed)` | bypass flag toggled |

**Output (engine → editor)** — `evaluate(target_node_id, frame)` runs on a
worker thread and returns a dict:

| Key | Meaning |
| --- | --- |
| `status`, `error` | `"ok"` or `"error"` with a message |
| `frame`, `target_node_id`, `eval_ms` | what was evaluated and how long it took |
| `image` | `QImage` for image outputs (see `output_kind`) |
| `mesh` | optional mesh dict shown instead of the image |
| `label` | short text for the viewport header |
| `vertex_count`, `face_count` | geometry statistics |

Geometry is fetched after evaluation with `get_preview_mesh(node_id)`
(`positions`, `normals`, `indices` NumPy arrays) and, for per-point attributes,
`get_school_attributes(node_id)`.

Optional hooks: `output_kind(node_type)` returns `"image"` or `"geometry"`;
`can_write(node_type)` and `write_image(...)` render to disk; `clear()` resets.

## Plug in an engine

```python
from dynalink_ui.app import main, register_backend
from my_engine import MyBackend          # subclass of BackendBridge

register_backend("my_engine", lambda schema, **options: MyBackend(schema, **options))
main(["--backend", "my_engine", "--schema", "my_nodes.json"])
```

`MainWindow` also emits `image_result_ready(result, label)` for every image
result, so a host application can add its own viewports.

## Layout

| Path | Contents |
| --- | --- |
| `dynalink_ui/app.py` | main window, timeline, frame cache, backend registry, CLI |
| `dynalink_ui/ui/` | node graph items and viewer, property panel, timeline, viewport, spreadsheet, animation editor |
| `dynalink_ui/bridge/` | `BackendBridge`, async evaluation runner, mock backend |
| `dynalink_ui/schema/` | schema loader |
| `dynalink_ui/serialization/` | project JSON load / save |
| `schemas/nodes_schema.json` | example schema |

## License

Apache-2.0. See `LICENSE` and `NOTICE`.
