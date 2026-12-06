# SPDX-License-Identifier: LGPL-2.1-or-later
"""Export a flow-trajectory animation as a GIF or an MP4 video.

Frames are drawn one by one at exact times (not caught from the live view), so the video
is smooth however slow the machine. Each frame is drawn at two or three times the size and
scaled down, which smooths every edge; line widths and text grow with it so the picture
looks as it does on screen. The markers repeat after a fixed time (one *loop*), so a video
of whole loops plays round without a jump.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

import FreeCADGui
from PySide import QtCore, QtGui

GIF, MP4 = "GIF", "MP4"
FORMATS = (GIF, MP4)
FPS = {GIF: (20, 25, 50), MP4: (25, 30, 50, 60)}         # a GIF counts time in hundredths of a second
QUALITY = {"Draft": 1, "High": 2, "Best": 3}            # each frame drawn this many times larger
MAX_SIDE = 8192                                          # the largest frame the 3D view is asked to draw


class ExportError(Exception):
    """A sentence for the user saying why the export could not be made."""


class Cancelled(Exception):
    pass


# -- timing ----------------------------------------------------------------------------------
def loop_seconds(speed: float) -> float:
    """After this many seconds the markers are back where they started."""
    from ..results import flowpaths as FP

    return FP.TRAVEL_S / FP.MARKERS_PER_PATH / max(speed, 1e-3)


def plan(speed, seconds, fps):
    """(frames, seconds between frames, loops): whole loops lasting at least *seconds*,
    with a whole number of frames in each, so the end runs into the start."""
    loop = loop_seconds(speed)
    loops = max(1, int(round(seconds / loop)))
    per_loop = max(2, int(round(loop * fps)))
    return per_loop * loops, loop / per_loop, loops


def frame_size(view, width):
    """The video's size in pixels: *width* wide (or the view's own width) with the view's
    shape, both sides even (H.264 needs that)."""
    vw, vh = view.getSize()
    vw, vh = max(vw, 64), max(vh, 64)
    w = int(width or vw)
    h = int(round(w * vh / vw))
    return w + w % 2, h + h % 2


# -- encoders ---------------------------------------------------------------------------------
def ffmpeg_path() -> str:
    """An ffmpeg next to FreeCAD's Python (conda builds, the AppImage) or on the PATH."""
    here = os.path.dirname(sys.executable)
    for name in ("ffmpeg", "ffmpeg.exe"):
        p = os.path.join(here, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return ""


def has_pillow() -> bool:
    try:
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


def can_make(fmt) -> str:
    """'' when *fmt* can be written here, else a sentence saying what is missing."""
    if fmt == GIF and (ffmpeg_path() or has_pillow()):
        return ""
    if fmt == MP4 and ffmpeg_path():
        return ""
    need = "ffmpeg" if fmt == MP4 else "ffmpeg or the Pillow Python package"
    return f"Making a {fmt} needs {need}, which was not found. Install it (for example from your package manager) and restart FreeCAD."


def _h264(ffmpeg):
    """The best H.264 encoder this ffmpeg has, with its settings for a crisp result."""
    try:
        from ..foam.environment import popen_options

        out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True,
                             timeout=20, **popen_options()).stdout
    except Exception:  # noqa: BLE001
        out = ""
    if " libx264 " in out:
        return ["-c:v", "libx264", "-preset", "slow", "-crf", "14", "-tune", "animation"]
    if " libopenh264 " in out:
        return ["-c:v", "libopenh264", "-b:v", "16M"]
    return ["-c:v", "mpeg4", "-q:v", "2"]


def _run(cmd):
    from ..foam.environment import popen_options

    r = subprocess.run(cmd, capture_output=True, text=True, **popen_options())
    if r.returncode != 0:
        tail = "\n".join((r.stderr or "").strip().splitlines()[-4:])
        raise ExportError(f"ffmpeg could not write the video:\n{tail}")


def encode(frames_dir, count, fps, fmt, out, loops_in_file=1):
    """Turn frame00000.png … into *out*. The frames are one stretch that runs into itself;
    an MP4 repeats them *loops_in_file* times (a GIF loops by itself)."""
    ffmpeg = ffmpeg_path()
    pattern = os.path.join(frames_dir, "frame%05d.png")
    if fmt == MP4:
        if not ffmpeg:
            raise ExportError(can_make(MP4))
        _run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-stream_loop", str(loops_in_file - 1),
              "-framerate", str(fps), "-i", pattern, *_h264(ffmpeg), "-pix_fmt", "yuv420p",
              "-movflags", "+faststart", out])
        return
    if ffmpeg:
        # one palette for the whole clip (no flicker between frames), error-diffusion dither
        # for smooth shading, re-dithered only where a frame changes (no crawling speckle)
        graph = ("split[a][b];[a]palettegen=max_colors=256:stats_mode=full[p];"
                 "[b][p]paletteuse=dither=sierra2_4a:diff_mode=rectangle")
        _run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-framerate", str(fps), "-i", pattern,
              "-filter_complex", graph, "-loop", "0", out])
        return
    _pillow_gif(frames_dir, count, fps, out)


def _pillow_gif(frames_dir, count, fps, out):
    from PIL import Image

    names = [os.path.join(frames_dir, f"frame{i:05d}.png") for i in range(count)]
    imgs = [Image.open(n).convert("RGB") for n in names]
    # one palette from a strip of frames across the clip, so colours don't jump
    pick = imgs[:: max(1, len(imgs) // 8)][:8]
    w, h = pick[0].size
    strip = Image.new("RGB", (w, h * len(pick)))
    for i, im in enumerate(pick):
        strip.paste(im, (0, i * h))
    pal = strip.quantize(256, method=Image.Quantize.MEDIANCUT)
    frames = [im.quantize(palette=pal, dither=Image.Dither.FLOYDSTEINBERG) for im in imgs]
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=int(round(1000 / fps)),
                   loop=0, optimize=False, disposal=1)


# -- drawing ------------------------------------------------------------------------------------
class _Thicker:
    """Scale every line width, point size and font in the scene by *k* while frames are
    drawn larger than the view, then put them back."""

    def __init__(self, root, k):
        from pivy import coin

        self.saved = []
        self.nodes = []
        if abs(k - 1.0) < 1e-6:
            return
        seen = set()
        for kind in (coin.SoDrawStyle, coin.SoFont):
            sa = coin.SoSearchAction()
            sa.setType(kind.getClassTypeId())
            sa.setInterest(coin.SoSearchAction.ALL)
            sa.setSearchingAll(True)
            sa.apply(root)
            for path in sa.getPaths():
                node = path.getTail()
                key = int(node.this)                 # the C++ node: shared ones are met more than once
                if key in seen:
                    continue
                seen.add(key)
                node = coin.cast(node, kind.__name__)
                self.nodes.append(node)
                node.ref()
                fields = ("lineWidth", "pointSize") if kind is coin.SoDrawStyle else ("size",)
                for name in fields:
                    f = getattr(node, name)
                    value, ignored = f.getValue(), f.isIgnored()
                    self.saved.append((f, value, ignored))
                    f.setValue((value or 1.0) * k)
                    f.setIgnored(ignored)

    def restore(self):
        for f, value, ignored in reversed(self.saved):
            f.setValue(value)
            f.setIgnored(ignored)
        self.saved = []
        for n in self.nodes:
            n.unref()
        self.nodes = []


def _swap_in(vp, args, style, speed, show_paths):
    """Put a fresh animation in the plot's place in the scene (the live one, or still
    trajectories, are kept aside). Returns (animation, put_back)."""
    from pivy import coin

    from ..results import flowpaths as FP

    kept = [vp.root.getChild(i) for i in range(vp.root.getNumChildren())]
    for n in kept:
        n.ref()
    vp.root.removeAllChildren()
    node = coin.SoSeparator()
    if show_paths:
        node.addChild(FP.static_node(args["paths"], style, args["radius"], args["vmin"], args["vmax"],
                                     args["cmap"], args["width"], args["bands"], faint=True))
    anim = FP.Animation(args["paths"], style, args["radius"], args["vmin"], args["vmax"], args["cmap"],
                        speed, args["bands"])
    node.addChild(anim.root)
    vp.root.addChild(node)

    def put_back():
        vp.root.removeAllChildren()
        for n in kept:
            vp.root.addChild(n)
            n.unref()

    return anim, put_back


def export(obj, out, fmt=GIF, width=0, fps=25, seconds=0.0, quality="High", style=None, speed=None,
           show_paths=None, progress=None):
    """Write the animation of trajectory plot *obj* to *out*. *progress(done, total, text)*
    is called as it goes and may raise Cancelled. Returns *out*."""
    from ..results import flowpaths as FP

    vp = obj.ViewObject.Proxy
    args = getattr(vp, "export_args", None)
    if not args:
        raise ExportError("The trajectories have nothing to animate yet: update the plot first.")
    if fmt not in FORMATS:
        raise ExportError(f"Unknown format {fmt}.")
    missing = can_make(fmt)
    if missing:
        raise ExportError(missing)
    style = style or args["style"]
    if style not in FP.STYLES:
        style = "Spheres"
    speed = float(speed or args["speed"] or 1.0)
    show_paths = args["show_paths"] if show_paths is None else bool(show_paths)
    gd = FreeCADGui.ActiveDocument
    view = gd.ActiveView if gd else None
    if view is None or not hasattr(view, "saveImage"):
        raise ExportError("There is no 3D view to draw the animation in.")
    if not obj.ViewObject.Visibility:
        obj.ViewObject.Visibility = True
    w, h = frame_size(view, width)
    k = QUALITY.get(quality, 2)
    while k > 1 and max(w, h) * k > MAX_SIDE:
        k -= 1
    vw, _vh = view.getSize()
    scale = (w * k) / max(vw, 1)                 # lines and text keep their size on screen, relatively
    count, dt, loops = plan(speed, seconds or loop_seconds(speed), fps)
    if fmt == GIF:
        loops = 1                               # a GIF plays its one loop round for ever
    count //= max(loops, 1)                     # every loop is the same: draw one, repeat it
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)

    vp.pause(True)
    anim, put_back = _swap_in(vp, args, style, speed, show_paths)
    thick = _Thicker(view.getSceneGraph(), scale)
    tmp = tempfile.mkdtemp(prefix="solidflow_anim_")
    try:
        big = os.path.join(tmp, "big.png")
        for i in range(count):
            if progress:
                progress(i, count + 1, f"Drawing frame {i + 1} of {count}")
            anim.frame(i * dt)
            view.saveImage(big, w * k, h * k, "Current")
            img = QtGui.QImage(big)
            if img.isNull():
                raise ExportError("The 3D view could not draw a frame offscreen.")
            if k > 1:
                img = img.scaled(w, h, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
            img = img.convertToFormat(QtGui.QImage.Format_RGB888)
            if not img.save(os.path.join(tmp, f"frame{i:05d}.png"), "PNG"):
                raise ExportError("A frame could not be saved in the temporary folder.")
        if progress:
            progress(count, count + 1, f"Writing the {fmt}")
        encode(tmp, count, fps, fmt, out, loops)
    finally:
        thick.restore()
        put_back()
        vp.pause(False)
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def default_path(obj, fmt):
    from ..objects import study as ST
    from .capture import _safe

    study = ST.study_of(obj)
    folder = os.path.join(getattr(study, "CaseFolder", "") or os.path.expanduser("~"), "pictures")
    return os.path.join(folder, _safe(obj.Label) + (".gif" if fmt == GIF else ".mp4"))


def estimate(count, w, h, fmt) -> str:
    """A rough file size, to say before exporting."""
    if fmt == GIF:
        mb = count * w * h * 0.04 / 1e6
    else:
        mb = count * w * h * 0.004 / 1e6
    return f"{mb:.1f} MB" if mb >= 1 else f"{max(mb * 1000, 50):.0f} kB"


def open_folder(path):
    QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(os.path.dirname(path)))
