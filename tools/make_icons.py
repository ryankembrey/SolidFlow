# SPDX-License-Identifier: LGPL-2.1-or-later
"""Generate the workbench icons (simple isometric style, one accent colour per toolbar).

Run:  python3 tools/make_icons.py   (writes freecad/SolidFlow/resources/icons/*.svg)
"""
import os

OUT = os.path.join(os.path.dirname(__file__), "..", "freecad", "SolidFlow", "resources", "icons")
INK = "#2e3440"
ACCENT = {"study": "#3d7bd9", "setup": "#17a398", "mesh": "#8a5cd1", "run": "#3aa655", "results": "#e8833a",
          "warn": "#e0a020"}


def light(hex_, f=0.55):
    r, g, b = (int(hex_[i:i + 2], 16) for i in (1, 3, 5))
    r, g, b = (int(c + (255 - c) * f) for c in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def svg(body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
            f'<g stroke="{INK}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round">{body}</g></svg>')


def pipe(c, x=10, y=20, w=44, h=24):
    """isometric-ish horizontal pipe"""
    r = h / 2
    return (f'<path d="M{x},{y} h{w} a{r * 0.45},{r} 0 0 1 0,{h} h{-w} z" fill="{light(c)}"/>'
            f'<ellipse cx="{x}" cy="{y + r}" rx="{r * 0.45}" ry="{r}" fill="{c}"/>'
            f'<ellipse cx="{x}" cy="{y + r}" rx="{r * 0.22}" ry="{r * 0.5}" fill="#ffffff"/>')


def arrow(x1, y1, x2, y2, c, w=4):
    import math
    a = math.atan2(y2 - y1, x2 - x1)
    hx, hy = 9 * math.cos(a), 9 * math.sin(a)
    px, py = -hy * 0.6, hx * 0.6
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2 - hx * 0.6}" y2="{y2 - hy * 0.6}" stroke="{c}" stroke-width="{w}"/>'
            f'<path d="M{x2},{y2} L{x2 - hx + px},{y2 - hy + py} L{x2 - hx - px},{y2 - hy - py} z" fill="{c}" '
            f'stroke="{c}" stroke-width="1.5"/>')


def plane(c, y=34):
    return f'<path d="M8,{y} L32,{y - 12} L58,{y} L34,{y + 12} z" fill="{c}" fill-opacity="0.85"/>'


def wave(c, y=32, amp=6):
    return (f'<path d="M6,{y} C16,{y - amp * 2} 24,{y + amp * 2} 34,{y} S50,{y - amp * 2} 58,{y}" fill="none" '
            f'stroke="{c}" stroke-width="4"/>')


ICONS = {}
S, U, M, R, Re = ACCENT["study"], ACCENT["setup"], ACCENT["mesh"], ACCENT["run"], ACCENT["results"]

ICONS["Workbench"] = svg(pipe(S, 8, 14, 46, 26) + wave("#ffffff", 27, 3).replace(INK, "#fff")
                         + arrow(14, 52, 46, 52, U, 4))
ICONS["Study"] = svg(pipe(S, 10, 16, 44, 24) + arrow(18, 28, 48, 28, "#ffffff", 3))
ICONS["NewStudy"] = svg(pipe(S, 10, 22, 40, 22) + f'<circle cx="49" cy="15" r="11" fill="{R}"/>'
                        f'<path d="M49,9 v12 M43,15 h12" stroke="#fff" stroke-width="3.5"/>')
ICONS["Dependencies"] = svg(f'<rect x="10" y="12" width="44" height="40" rx="5" fill="{light(S)}"/>'
                            f'<path d="M18,26 l5,5 l9,-10" fill="none" stroke="{R}" stroke-width="4"/>'
                            f'<path d="M18,42 l5,5 l9,-10" fill="none" stroke="{R}" stroke-width="4"/>'
                            f'<line x1="38" y1="27" x2="48" y2="27"/><line x1="38" y1="43" x2="48" y2="43"/>')
ICONS["Lid"] = svg(pipe("#9aa3ad", 16, 18, 38, 28) + f'<ellipse cx="16" cy="32" rx="7" ry="14" fill="{U}"/>'
                   + arrow(2, 32, 12, 32, U, 3))
ICONS["FluidVolume"] = svg(f'<path d="M12,22 h40 a6,12 0 0 1 0,24 h-40 z" fill="{light("#4f9fe8", 0.25)}"/>'
                           f'<ellipse cx="12" cy="34" rx="6" ry="12" fill="#4f9fe8"/>' + wave("#ffffff", 34, 2))
ICONS["FluidVolumeLeak"] = svg(f'<path d="M12,22 h40 a6,12 0 0 1 0,24 h-40 z" fill="{light(ACCENT["warn"], 0.4)}"/>'
                               f'<ellipse cx="12" cy="34" rx="6" ry="12" fill="{ACCENT["warn"]}"/>'
                               f'<path d="M50,8 l6,10 h-12 z" fill="{ACCENT["warn"]}"/>')
ICONS["LeakCheck"] = svg(pipe(U, 8, 18, 38, 26) + f'<circle cx="44" cy="40" r="10" fill="#fff"/>'
                         f'<line x1="51" y1="47" x2="58" y2="54" stroke-width="4"/>')
ICONS["Fluid"] = svg(f'<path d="M32,8 C24,22 16,30 16,40 a16,16 0 0 0 32,0 C48,30 40,22 32,8 z" fill="{U}"/>'
                     f'<path d="M24,42 a8,8 0 0 0 8,8" fill="none" stroke="#fff" stroke-width="3"/>')
ICONS["BoundaryCondition"] = svg(plane(light(U)) + arrow(32, 6, 32, 32, U))
ICONS["Inlet"] = svg(f'<ellipse cx="40" cy="32" rx="9" ry="20" fill="{light(U)}"/>' + arrow(4, 32, 34, 32, U, 5))
ICONS["Outlet"] = svg(f'<ellipse cx="22" cy="32" rx="9" ry="20" fill="{light(U)}"/>' + arrow(26, 32, 58, 32, U, 5))
ICONS["Wall"] = svg(f'<path d="M10,14 h12 v40 h-12 z" fill="{light("#9aa3ad")}"/>'
                    + "".join(f'<line x1="10" y1="{y}" x2="22" y2="{y - 8}" stroke-width="1.8"/>'
                              for y in (24, 34, 44, 54)) + wave(U, 32, 4).replace('M6', 'M26'))
ICONS["Goal"] = svg(f'<circle cx="32" cy="32" r="22" fill="#fff"/><circle cx="32" cy="32" r="14" fill="{light(U)}"/>'
                    f'<circle cx="32" cy="32" r="6" fill="{U}"/>')
ICONS["FolderConditions"] = svg(f'<path d="M6,18 h18 l5,6 h29 v28 h-52 z" fill="{light(U, 0.35)}"/>'
                                + arrow(20, 38, 44, 38, "#fff", 3))
ICONS["FolderGoals"] = svg(f'<path d="M6,18 h18 l5,6 h29 v28 h-52 z" fill="{light(U, 0.35)}"/>'
                           f'<circle cx="32" cy="38" r="8" fill="#fff"/><circle cx="32" cy="38" r="3" fill="{U}"/>')
ICONS["FolderResults"] = svg(f'<path d="M6,18 h18 l5,6 h29 v28 h-52 z" fill="{light(Re, 0.35)}"/>'
                             + wave("#ffffff", 38, 3))
grid = "".join(f'<line x1="{x}" y1="12" x2="{x}" y2="52" stroke-width="1.6"/>' for x in (20, 32, 44)) + \
       "".join(f'<line x1="8" y1="{y}" x2="56" y2="{y}" stroke-width="1.6"/>' for y in (22, 32, 42))
ICONS["Mesh"] = svg(f'<rect x="8" y="12" width="48" height="40" fill="{light(M)}"/>' + grid +
                    f'<rect x="8" y="12" width="48" height="40" fill="none"/>')
ICONS["Refinement"] = svg(f'<rect x="8" y="12" width="48" height="40" fill="{light(M)}"/>' + grid +
                          "".join(f'<line x1="{x}" y1="32" x2="{x}" y2="52" stroke-width="1.2"/>' for x in (38, 50)) +
                          "".join(f'<line x1="32" y1="{y}" x2="56" y2="{y}" stroke-width="1.2"/>' for y in (37, 47)) +
                          f'<rect x="32" y="32" width="24" height="20" fill="{M}" fill-opacity="0.45"/>'
                          f'<rect x="8" y="12" width="48" height="40" fill="none"/>')
ICONS["PreviewMesh"] = svg(f'<rect x="6" y="10" width="40" height="34" fill="{light(M)}"/>' +
                           "".join(f'<line x1="{x}" y1="10" x2="{x}" y2="44" stroke-width="1.5"/>' for x in (19, 32)) +
                           "".join(f'<line x1="6" y1="{y}" x2="46" y2="{y}" stroke-width="1.5"/>' for y in (21, 32)) +
                           f'<circle cx="44" cy="42" r="10" fill="#fff"/><line x1="51" y1="49" x2="58" y2="56" '
                           f'stroke-width="4"/>')
ICONS["Run"] = svg(f'<path d="M18,10 L52,32 L18,54 z" fill="{R}"/>')
ICONS["Continue"] = svg(f'<rect x="10" y="12" width="9" height="40" rx="2" fill="{R}"/>'
                        f'<path d="M26,12 L56,32 L26,52 z" fill="{R}"/>')
ICONS["Stop"] = svg(f'<rect x="14" y="14" width="36" height="36" rx="4" fill="{ACCENT["warn"]}"/>')
ICONS["Monitor"] = svg(f'<rect x="8" y="10" width="48" height="40" rx="4" fill="#fff"/>'
                       f'<polyline points="12,40 22,34 30,38 40,22 52,20" fill="none" stroke="{R}" stroke-width="3.5"/>')
ICONS["CutPlot"] = svg(f'<path d="M8,38 L32,24 L58,38 L34,52 z" fill="url(#g)"/>'
                       f'<defs><linearGradient id="g" x1="0" x2="1"><stop offset="0" stop-color="#3060e0"/>'
                       f'<stop offset="0.5" stop-color="#40d060"/><stop offset="1" stop-color="#e04020"/>'
                       f'</linearGradient></defs>' + arrow(32, 6, 32, 22, Re, 3))
ICONS["SurfacePlot"] = svg(f'<defs><linearGradient id="h" x1="0" x2="1"><stop offset="0" stop-color="#3060e0"/>'
                           f'<stop offset="0.5" stop-color="#40d060"/><stop offset="1" stop-color="#e04020"/>'
                           f'</linearGradient></defs><path d="M10,20 h40 a7,14 0 0 1 0,28 h-40 z" fill="url(#h)"/>'
                           f'<ellipse cx="10" cy="34" rx="7" ry="14" fill="#3060e0"/>')
ICONS["Trajectories"] = svg(wave("#3060e0", 22, 4) + wave("#40b060", 34, 4) + wave(Re, 46, 4))
ICONS["GoalTable"] = svg(f'<rect x="8" y="10" width="48" height="44" rx="3" fill="#fff"/>'
                         f'<rect x="8" y="10" width="48" height="10" fill="{light(Re)}"/>'
                         + "".join(f'<line x1="8" y1="{y}" x2="56" y2="{y}" stroke-width="1.5"/>' for y in (31, 42))
                         + '<line x1="34" y1="10" x2="34" y2="54" stroke-width="1.5"/>')
ICONS["UpdateResults"] = svg(f'<path d="M48,22 A18,18 0 1 0 50,38" fill="none" stroke="{Re}" stroke-width="5"/>'
                             f'<path d="M52,10 L50,26 L36,20 z" fill="{Re}"/>')
ICONS["ParaView"] = svg(f'<rect x="8" y="10" width="48" height="44" rx="6" fill="{light(Re)}"/>'
                        f'<text x="32" y="41" font-family="sans-serif" font-size="22" font-weight="bold" '
                        f'text-anchor="middle" fill="{INK}" stroke="none">PV</text>')
ICONS["Isosurface"] = svg(f'<path d="M10,40 C10,22 22,12 32,20 C40,10 56,18 54,34 C58,46 44,56 32,50 '
                          f'C20,58 8,52 10,40 z" fill="{light(Re, 0.2)}"/>'
                          f'<path d="M20,38 C22,30 30,28 34,32" fill="none" stroke="#fff" stroke-width="3"/>')
ICONS["Probes"] = svg(f'<path d="M32,56 L20,30 A13,13 0 1 1 44,30 z" fill="{Re}"/>'
                      f'<circle cx="32" cy="24" r="6" fill="#fff"/>')
ICONS["XYPlot"] = svg(f'<rect x="8" y="8" width="48" height="48" rx="3" fill="#fff"/>'
                      '<polyline points="14,14 14,50 52,50" fill="none" stroke-width="2"/>'
                      f'<polyline points="16,22 26,26 34,36 42,40 50,46" fill="none" stroke="{Re}" '
                      f'stroke-width="4"/>')
ICONS["MeshCheck"] = svg(f'<rect x="4" y="16" width="26" height="26" fill="{light(M)}"/>'
                         '<line x1="17" y1="16" x2="17" y2="42" stroke-width="1.5"/>'
                         '<line x1="4" y1="29" x2="30" y2="29" stroke-width="1.5"/>'
                         f'<rect x="34" y="16" width="26" height="26" fill="{light(M)}"/>'
                         + "".join(f'<line x1="{x}" y1="16" x2="{x}" y2="42" stroke-width="1.2"/>'
                                   for x in (40.5, 47, 53.5))
                         + "".join(f'<line x1="34" y1="{y}" x2="60" y2="{y}" stroke-width="1.2"/>'
                                   for y in (22.5, 29, 35.5))
                         + f'<circle cx="32" cy="50" r="9" fill="{R}"/>'
                           '<path d="M27,50 l4,4 l7,-8" fill="none" stroke="#fff" stroke-width="3"/>')
ICONS["Domain"] = svg(f'<path d="M10,20 L22,10 H58 V42 L46,54 H10 z" fill="{light(U, 0.75)}" '
                      'stroke-dasharray="4 3"/>'
                      '<path d="M10,20 H46 V54 M46,20 L58,10" fill="none" stroke-dasharray="4 3"/>'
                      f'<ellipse cx="34" cy="37" rx="9" ry="7" fill="#9aa3ad"/>' + arrow(4, 37, 22, 37, U, 4))
ICONS["Clone"] = svg(pipe(light(S, 0.3), 16, 10, 38, 20) + pipe(S, 6, 30, 38, 20))
ICONS["Compare"] = svg(f'<rect x="8" y="30" width="12" height="24" fill="{light(Re)}"/>'
                       f'<rect x="26" y="14" width="12" height="40" fill="{Re}"/>'
                       f'<rect x="44" y="24" width="12" height="30" fill="{light(Re)}"/>'
                       '<line x1="4" y1="56" x2="60" y2="56" stroke-width="2.5"/>')
ICONS["Sweep"] = svg(f'<rect x="8" y="8" width="48" height="48" rx="3" fill="#fff"/>'
                     + "".join(f'<circle cx="{x}" cy="{y}" r="4" fill="{Re}"/>'
                               for x, y in ((16, 44), (26, 36), (36, 30), (46, 26)))
                     + f'<polyline points="16,44 26,36 36,30 46,26" fill="none" stroke="{Re}" stroke-width="2.5"/>'
                     + '<path d="M14,52 h36" stroke-width="2"/><path d="M44,48 l6,4 l-6,4" fill="none" '
                       'stroke-width="2"/>')
ICONS["Report"] = svg('<path d="M14,6 h26 l12,12 v40 h-38 z" fill="#fff"/><path d="M40,6 v12 h12" fill="none"/>'
                      f'<rect x="20" y="36" width="6" height="14" fill="{light(Re)}" stroke-width="1.5"/>'
                      f'<rect x="29" y="28" width="6" height="22" fill="{Re}" stroke-width="1.5"/>'
                      f'<rect x="38" y="32" width="6" height="18" fill="{light(Re)}" stroke-width="1.5"/>'
                      '<line x1="20" y1="18" x2="34" y2="18" stroke-width="2"/>')

# a finned heat sink: a body that conducts heat
ICONS["Solid"] = svg(f'<rect x="8" y="42" width="48" height="12" rx="2" fill="#a7b0ba"/>'
                     + "".join(f'<rect x="{x}" y="14" width="7" height="28" fill="#c6cdd4"/>' for x in (11, 23, 35, 47))
                     + f'<path d="M28,6 c-3,3 3,5 0,8" fill="none" stroke="{Re}" stroke-width="2.5"/>'
                     + f'<path d="M40,6 c-3,3 3,5 0,8" fill="none" stroke="{Re}" stroke-width="2.5"/>')

os.makedirs(OUT, exist_ok=True)
ICONS["Check"] = svg(f'<rect x="12" y="8" width="40" height="48" rx="4" fill="{light(R)}"/>'
                     f'<path d="M20,22 l5,5 l9,-10 M20,38 l5,5 l9,-10" fill="none" stroke="{R}" stroke-width="4"/>'
                     f'<path d="M38,24 h8 M38,40 h8" stroke="{INK}"/>')
ICONS["SeeThrough"] = svg(f'<rect x="10" y="14" width="44" height="36" rx="4" fill="{light(S)}" fill-opacity="0.35"/>'
                          + wave(Re, 32, 5))
ICONS["Labels"] = svg(f'<path d="M10,20 h28 l12,12 l-12,12 h-28 z" fill="{U}"/>'
                      f'<circle cx="18" cy="32" r="3.5" fill="#ffffff"/>')
ICONS["Capture"] = svg(f'<rect x="8" y="18" width="48" height="34" rx="5" fill="{light(Re)}"/>'
                       f'<path d="M22,18 l4,-6 h12 l4,6" fill="{light(Re)}"/>'
                       f'<circle cx="32" cy="35" r="10" fill="{Re}"/><circle cx="32" cy="35" r="4" fill="#ffffff"/>')

ICONS["Porous"] = svg(f'<rect x="10" y="12" width="44" height="40" rx="4" fill="{light(U)}"/>'
                      + "".join(f'<circle cx="{x}" cy="{y}" r="3.2" fill="{U}" stroke-width="1.5"/>'
                                for x in (20, 32, 44) for y in (22, 32, 42)))

ICONS["Particles"] = svg(f'<path d="M8 50 Q 26 30 56 14" fill="none" stroke="{light(U)}" stroke-width="5"/>'
                         + "".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{U}"/>'
                                   for x, y, r in ((14, 44, 4), (24, 36, 5.5), (36, 28, 3.5), (44, 22, 5),
                                                   (54, 14, 3), (30, 46, 3), (46, 36, 3.5))))

ICONS["Rotating"] = svg(f'<circle cx="32" cy="32" r="8" fill="{light(U)}"/>'
                        f'<path d="M32 10 A22 22 0 1 1 12 22" fill="none" stroke="{U}" stroke-width="4"/>'
                        f'<path d="M6 16 L12 24 L19 17" fill="none" stroke="{U}" stroke-width="4"/>')

ICONS["Play"] = svg(f'<circle cx="32" cy="32" r="24" fill="{light(Re)}"/><path d="M26,20 L46,32 L26,44 z" fill="{Re}"/>')
ICONS["Pause"] = svg(f'<circle cx="32" cy="32" r="24" fill="{light(Re)}"/>'
                     f'<rect x="23" y="20" width="7" height="24" fill="{Re}"/><rect x="35" y="20" width="7" height="24" fill="{Re}"/>')

ICONS["Time"] = svg(f'<circle cx="32" cy="34" r="22" fill="{light(Re)}"/>'
                    f'<path d="M32 20 V34 L42 40" fill="none" stroke="{Re}" stroke-width="4"/>'
                    f'<path d="M24 8 H40" stroke-width="4"/>')

ICONS["Video"] = svg(f'<rect x="6" y="14" width="52" height="38" rx="4" fill="{light(Re)}"/>'
                     + "".join(f'<rect x="{x}" y="17" width="5" height="4" fill="#ffffff" stroke-width="1.5"/>'
                               f'<rect x="{x}" y="45" width="5" height="4" fill="#ffffff" stroke-width="1.5"/>'
                               for x in (11, 21, 31, 41))
                     + f'<path d="M26,25 L42,33 L26,41 z" fill="{Re}"/>')

for name, text in ICONS.items():
    with open(os.path.join(OUT, name + ".svg"), "w") as f:
        f.write(text)
print(len(ICONS), "icons")
