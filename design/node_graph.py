"""
DynaLink node graph -> standalone SVG (+ PNG if rsvg-convert is available).

Everything (nodes, wires, port dots, icons, text) is plain SVG,
no web fonts or foreignObject, so the icons survive any export.

Usage:
    python node_graph.py            # writes node_graph.svg (+ .png via rsvg-convert or PySide6)
"""
import shutil
import subprocess

# ---------------------------------------------------------------- style
W, H = 1080, 940
FONT = "Segoe UI, Arial, Helvetica, sans-serif"
TEXT_1 = "#1F1F1E"      # node name
TEXT_2 = "#6B6A66"      # note / header
ICON = "#4A4945"
TEAL_FILL, TEAL_STROKE, TEAL_WIRE = "#E1F5EE", "#0F6E56", "#1D9E75"
PURP_FILL, PURP_STROKE, PURP_WIRE = "#EEEDFE", "#534AB7", "#7F77DD"
R = 16          # node radius
PORT = 2.4      # port dot radius
GAP = R + PORT  # port centre distance from node centre (tangent)

# ---------------------------------------------------------------- icons (24x24, stroke-based)
ICONS = {
    "circle":   '<circle cx="12" cy="12" r="8"/>',
    "stack3":   '<path d="M12 4 4 8l8 4 8-4z"/><path d="m4 12 8 4 8-4"/><path d="m4 16 8 4 8-4"/>',
    "sine":     '<path d="M3 12q3-9 6 0t6 0 6 0"/>',
    "griddots": "".join(f'<circle cx="{x}" cy="{y}" r="1" fill="{ICON}"/>'
                        for x in (5, 12, 19) for y in (5, 12, 19)),
    "share":    '<circle cx="6" cy="12" r="3"/><circle cx="18" cy="6" r="3"/>'
                '<circle cx="18" cy="18" r="3"/><path d="m8.7 10.7 6.6-3.4M8.7 13.3l6.6 3.4"/>',
    "ripple":   '<path d="M3 7q3-3 6 0t6 0 6 0"/><path d="M3 12q3-3 6 0t6 0 6 0"/>'
                '<path d="M3 17q3-3 6 0t6 0 6 0"/>',
    "triangle": '<path d="M12 4 21 19H3z"/>',
    "clock":    '<circle cx="12" cy="12" r="8"/><path d="M12 7v5l3 3"/>',
    "box":      '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 12l8-4.5M12 12v9M12 12 4 7.5"/>',
    "grain":    "".join(f'<circle cx="{x}" cy="{y}" r="1" fill="{ICON}"/>'
                        for x, y in [(4.5, 9.5), (9.5, 4.5), (9.5, 14.5), (4.5, 19.5),
                                     (14.5, 9.5), (19.5, 4.5), (14.5, 19.5), (19.5, 14.5)]),
    "pulse":    '<path d="M3 12h4l3-6 4 12 3-6h4"/>',
    "stack2":   '<path d="M12 5 4 9l8 4 8-4z"/><path d="m4 15 8 4 8-4"/>',
    "layout":   '<rect x="4" y="4" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1"/>'
                '<rect x="4" y="13.5" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1"/>',
    "arrow":    '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "merge":    '<path d="M6 4v4a6 6 0 0 0 6 6 6 6 0 0 0 6-6V4"/><path d="M12 14v6"/>',
    "database": '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v6a8 3 0 0 0 16 0V6"/>'
                '<path d="M4 12v6a8 3 0 0 0 16 0v-6"/>',
}


def icon(name, cx, cy, size=17):
    s = size / 24
    return (f'<g transform="translate({cx - size / 2:.2f} {cy - size / 2:.2f}) scale({s:.4f})" '
            f'fill="none" stroke="{ICON}" stroke-width="2" stroke-linecap="round" '
            f'stroke-linejoin="round">{ICONS[name]}</g>')


def text(x, y, s, color, anchor="start"):
    # y is the visual centre of the line; +4 approximates a central baseline at 12px
    return (f'<text x="{x}" y="{y + 4}" font-family="{FONT}" font-size="12" fill="{color}" '
            f'text-anchor="{anchor}">{s}</text>')


def node(cx, cy, kind, ic, name, note):
    fill, stroke = (TEAL_FILL, TEAL_STROKE) if kind == "geo" else (PURP_FILL, PURP_STROKE)
    return (f'<circle cx="{cx}" cy="{cy}" r="{R}" fill="{fill}" stroke="{stroke}" stroke-width="1"/>'
            + icon(ic, cx, cy)
            + text(cx + 24, cy - 7, name, TEXT_1)
            + text(cx + 24, cy + 8, note, TEXT_2))


def dot(x, y, color):
    return f'<circle cx="{x}" cy="{y}" r="{PORT}" fill="{color}"/>'


# ---------------------------------------------------------------- layout data
# Each geometry stream runs down one column: geometry ops outside TimeInc, a dashed
# read-only reference to the rest geometry, the solved state inside TimeInc, through
# DynaLink and out to its output. Dynamics columns feed DynaLink from inside the zone.
GEO_ROWS = (96, 196)
STATE_Y = 336
GEO_COLS = {
    40:  [("circle", "Sphere", "geometry"), ("stack3", "Geo op A", "iterative / stateless"),
          ("box", "State A", "solved · cached")],
    210: [("griddots", "Geo input B", "geometry"), ("share", "Geo op B", "iterative / stateless"),
          ("box", "State B", "solved · cached")],
    380: [("stack2", "Geo input C", "geometry"), ("layout", "Geo op C", "iterative / stateless"),
          ("box", "State C", "solved · cached")],
}
DYN_ROWS = (336, 436, 536)
DYN_COLS = {
    620: [("triangle", "Dynamic input D", "initial state · frame 1"), ("clock", "Solver D", "single-step update"),
          ("box", "State output D", "updated state")],
    810: [("grain", "Dynamic input E", "initial state · frame 1"), ("pulse", "Solver E", "single-step update"),
          ("box", "State output E", "updated state")],
}
CAPSULE = dict(x=416, y=630, w=176, h=14)          # DynaLink & substep
CAP_Y = CAPSULE["y"] + CAPSULE["h"] / 2
GEO_PORTS = (436, 466, 496)                       # state A, B, C in; output A, B, C out
DYN_PORTS = (546, 576)                            # dynamics D, E
OUT_Y = 790
OUTPUTS = {300: ("sine", "Output A", "current frame"), 470: ("ripple", "Output B", "current frame"),
           640: ("grain", "Output C", "current frame")}
MERGE = (470, 890)
ZONE = "M20 272 H1056 L916 708 H400 L20 476 Z"


def curve(x0, y0, x1, y1, color, dashed=False):
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    mid = (y1 - y0) * 0.5
    return f'<path d="M{x0} {y0} C{x0} {y0 + mid} {x1} {y1 - mid} {x1} {y1}" stroke="{color}"{dash}/>'


def build():
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
           f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>']

    # TimeInc zone: everything in it is integrated in time and cached per frame
    out.append(f'<path d="{ZONE}" fill="{PURP_WIRE}" fill-opacity="0.16" '
               f'stroke="{PURP_WIRE}" stroke-opacity="0.6" stroke-width="0.8" stroke-linejoin="round"/>')
    out.append(text(24, 28, "Geometry / no time integration · may contain iterative solves", TEXT_2))
    out.append(text(1056, 254, "TimeInc / stateful · time-integrated · cached per frame", TEXT_2, anchor="end"))
    out.append(text(48, 262, "reference · rest geometry", TEXT_2))

    wires = []
    for x in GEO_COLS:
        a, b = GEO_ROWS
        wires.append(f'<line x1="{x}" y1="{a + GAP}" x2="{x}" y2="{b - GAP}" stroke="{TEAL_WIRE}"/>')
        # read-only reference: the state is not re-evaluated by the geometry each frame
        wires.append(f'<line x1="{x}" y1="{b + GAP}" x2="{x}" y2="{STATE_Y - GAP}" stroke="{TEAL_WIRE}" '
                     f'stroke-dasharray="5 4"/>')
    for x in DYN_COLS:
        for a, b in zip(DYN_ROWS, DYN_ROWS[1:]):
            wires.append(f'<line x1="{x}" y1="{a + GAP}" x2="{x}" y2="{b - GAP}" stroke="{PURP_WIRE}"/>')
    for x, px in zip(GEO_COLS, GEO_PORTS):
        wires.append(curve(x, STATE_Y + GAP, px, CAP_Y, TEAL_WIRE))
    for x, px in zip(DYN_COLS, DYN_PORTS):
        wires.append(curve(x, DYN_ROWS[-1] + GAP, px, CAP_Y, PURP_WIRE))
    # the same stream leaves DynaLink at the port it entered
    for px, ox in zip(GEO_PORTS, OUTPUTS):
        wires.append(curve(px, CAP_Y, ox, OUT_Y - GAP, TEAL_WIRE))
    for ox in OUTPUTS:
        wires.append(curve(ox, OUT_Y + GAP, MERGE[0], MERGE[1] - GAP, TEAL_WIRE))
    out.append(f'<g fill="none" stroke-width="1.2">{"".join(wires)}</g>')

    for x, items in GEO_COLS.items():
        for y, (ic, name, note) in zip(GEO_ROWS + (STATE_Y,), items):
            out.append(node(x, y, "geo", ic, name, note))
    for x, items in DYN_COLS.items():
        for y, (ic, name, note) in zip(DYN_ROWS, items):
            out.append(node(x, y, "dyn", ic, name, note))

    c = CAPSULE
    out.append(f'<rect x="{c["x"]}" y="{c["y"]}" width="{c["w"]}" height="{c["h"]}" rx="{c["h"] / 2}" '
               f'fill="{PURP_FILL}" stroke="{PURP_STROKE}" stroke-width="1"/>')
    out.append(text(606, 664, "DynaLink &amp; substep", TEXT_1))
    out.append(text(606, 680, "↻ N substeps per frame · calls each solver", TEXT_2))

    for ox, (ic, name, note) in OUTPUTS.items():
        out.append(node(ox, OUT_Y, "geo", ic, name, note))
    out.append(node(*MERGE, "geo", "merge", "Merge", "combined result"))

    dots = []
    for x in GEO_COLS:
        for i, y in enumerate(GEO_ROWS + (STATE_Y,)):
            if i > 0:
                dots.append(dot(x, y - GAP, TEAL_WIRE))
            dots.append(dot(x, y + GAP, TEAL_WIRE))
    for x in DYN_COLS:
        for i, y in enumerate(DYN_ROWS):
            if i > 0:
                dots.append(dot(x, y - GAP, PURP_WIRE))
            dots.append(dot(x, y + GAP, PURP_WIRE))
    dots += [dot(px, CAP_Y, TEAL_WIRE) for px in GEO_PORTS] + [dot(px, CAP_Y, PURP_WIRE) for px in DYN_PORTS]
    for ox in OUTPUTS:
        dots += [dot(ox, OUT_Y - GAP, TEAL_WIRE), dot(ox, OUT_Y + GAP, TEAL_WIRE)]
    dots.append(dot(MERGE[0], MERGE[1] - GAP, TEAL_WIRE))
    out.append("".join(dots))

    out.append("</svg>")
    return "\n".join(out)


def export_png(svg_path, png_path, zoom=3):
    if shutil.which("rsvg-convert"):
        subprocess.run(["rsvg-convert", "-z", str(zoom), "-o", png_path, svg_path], check=True)
        return True
    try:
        from PySide6 import QtCore, QtGui, QtSvg
    except ImportError:
        return False
    app = QtGui.QGuiApplication.instance() or QtGui.QGuiApplication([])
    image = QtGui.QImage(W * zoom, H * zoom, QtGui.QImage.Format.Format_ARGB32)
    image.fill(QtGui.QColor("white"))
    painter = QtGui.QPainter(image)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    QtSvg.QSvgRenderer(svg_path).render(painter, QtCore.QRectF(0, 0, W * zoom, H * zoom))
    painter.end()
    return image.save(png_path)


if __name__ == "__main__":
    svg = build()
    with open("node_graph.svg", "w", encoding="utf-8") as f:
        f.write(svg)
    print("wrote node_graph.svg")
    if export_png("node_graph.svg", "node_graph.png"):
        print("wrote node_graph.png (3x)")
    else:
        print("no rsvg-convert or PySide6: open the SVG in a browser / Inkscape to export PNG")
