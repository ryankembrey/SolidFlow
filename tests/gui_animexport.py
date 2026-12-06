# SPDX-License-Identifier: LGPL-2.1-or-later
"""Export Animation: a GIF and an MP4 of the tee's trajectories, made through the panel.
Checks the frame count and timing, that the clip loops without a jump, that edges are
smoothed, and that the scene (line widths, fonts, the live animation) is put back after.

Run with:  GWTF_SHOTS=/tmp/anim xvfb-run -a -s "-screen 0 1400x950x24" freecad tests/gui_animexport.py
"""
import json
import os
import subprocess
import time
import traceback

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

SHOTS = os.environ.get("GWTF_SHOTS", "/tmp/anim")
os.makedirs(SHOTS, exist_ok=True)
LOG = open(os.path.join(SHOTS, "anim.log"), "w")
FAILS = []


def log(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n")
    LOG.flush()


def check(ok, what):
    log("PASS" if ok else "FAIL", what)
    if not ok:
        FAILS.append(what)


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.02)


def draw_styles(root):
    from pivy import coin

    sa = coin.SoSearchAction()
    sa.setType(coin.SoDrawStyle.getClassTypeId())
    sa.setInterest(coin.SoSearchAction.ALL)
    sa.setSearchingAll(True)
    sa.apply(root)
    return sorted(coin.cast(p.getTail(), "SoDrawStyle").lineWidth.getValue() for p in sa.getPaths())


def probe(ffmpeg, path):
    """(frames, seconds, width, height) of a video, from ffprobe next to ffmpeg."""
    ffprobe = os.path.join(os.path.dirname(ffmpeg), "ffprobe")
    r = subprocess.run([ffprobe, "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_frames,width,height:format=duration", "-of", "json", path],
                       capture_output=True, text=True)
    d = json.loads(r.stdout or "{}")
    st = (d.get("streams") or [{}])[0]
    return (int(st.get("nb_read_frames", 0)), float(d.get("format", {}).get("duration", 0)),
            int(st.get("width", 0)), int(st.get("height", 0)))


def main():
    from freecad.SolidFlow import settings
    from freecad.SolidFlow.foam import environment as E
    from freecad.SolidFlow.gui import animexport as AX
    from freecad.SolidFlow.gui import run
    from freecad.SolidFlow.gui.example import make_example
    from freecad.SolidFlow.gui.panels import animexport as AP
    from freecad.SolidFlow.objects import results as RS
    from freecad.SolidFlow.objects import study as ST
    from freecad.SolidFlow.results import flowpaths as FP

    inst = E.load(*E.kind_of_path(os.environ.get("GWTF_FOAM", "/opt/envs/foam")))
    settings.save_install(inst)
    settings.set_selftest(inst, True)
    FreeCADGui.activateWorkbench("SolidFlowWorkbench")
    FreeCADGui.getMainWindow().resize(1400, 950)
    pump(1)

    # -- timing: whole loops, whole frames in each ------------------------------------------
    for speed, secs, fps in ((1.0, 0, 25), (1.0, 8.0, 60), (2.5, 3.0, 50)):
        loop = AX.loop_seconds(speed)
        count, dt, loops = AX.plan(speed, secs or loop, fps)
        check(abs(count * dt - loops * loop) < 1e-9 and abs(1 / dt - fps) / fps < 0.03,
              f"plan speed {speed}, {secs} s at {fps} fps: {count} frames, {loops} loops, {1 / dt:.2f} fps")

    study = make_example()
    pump(1)
    FreeCADGui.Control.closeDialog()
    doc = study.Document
    study.Mesh.Level = 1
    study.MaxIterations = 150
    doc.recompute()
    run.run_study(study, force=True)
    t0 = time.time()
    while run.running() and time.time() - t0 < 900:
        pump(0.5)
    pump(2)
    for w in QtWidgets.QApplication.topLevelWidgets():
        if w.isVisible() and isinstance(w, QtWidgets.QDialog):
            w.close()
    run.close_monitor()
    check(study.State == "Solved", f"the tee solves: {study.State}")
    for o in doc.Objects:
        if hasattr(o, "DataFile") and o.ViewObject:
            o.ViewObject.Visibility = False
    lid = next(o for o in doc.Objects if o.Label == "Lid: Inlet")
    tr = RS.make_trajectories(study, [lid])
    tr.Count = 40
    tr.Style = "Spheres"
    tr.Animate = True
    tr.Proxy.refresh(tr)
    pump(1)
    vp = tr.ViewObject.Proxy
    check(bool(getattr(vp, "export_args", None)), "the plot keeps what an export needs")
    part = doc.getObject("Tee")
    part.ViewObject.Transparency = 75
    view = FreeCADGui.ActiveDocument.ActiveView
    view.viewIsometric()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    pump(0.5)

    # -- the markers repeat after one loop -------------------------------------------------
    a = vp.export_args
    anim = FP.Animation(a["paths"], "Spheres", a["radius"], a["vmin"], a["vmax"], a["cmap"], 1.0, a["bands"])
    loop = AX.loop_seconds(1.0)

    def verts(t):
        anim.frame(t)
        return [tuple(v.getValue()) for v in anim.mesh.coords.point.getValues()] \
            if hasattr(anim.mesh, "coords") else None

    v0, v1 = verts(0.37), verts(0.37 + loop)
    if v0 is not None:
        import numpy as np

        diff = float(np.abs(np.asarray(v0) - np.asarray(v1)).max()) if v0 else 1.0
        check(diff < 1e-6, f"the markers are back where they were after one loop ({loop:.3f} s): {diff:.2g}")

    root = view.getSceneGraph()
    before = draw_styles(root)
    timer_was = vp._timer is not None and vp._timer.isActive()

    # -- GIF through the panel -------------------------------------------------------------
    AP.show(tr)
    pump(0.8)
    import gc

    panel = next(o for o in gc.get_objects() if isinstance(o, AP.ExportAnimationPanel) and not o._closing)
    gif = os.path.join(SHOTS, "tee.gif")
    panel.path.setText(gif)
    panel.size.setCurrentIndex(panel.size.findData(960))
    panel.fps.setCurrentIndex(panel.fps.findData(25))
    pump(0.3)
    QtWidgets.QApplication.primaryScreen().grabWindow(0).save(os.path.join(SHOTS, "panel.png"))
    t = time.time()
    panel._export()
    took = time.time() - t
    count, dt, _l = AX.plan(1.0, panel.length.value(), 25)
    log("gif:", took, "s for", count, "frames;", panel.info.text.text())
    check(os.path.isfile(gif) and os.path.getsize(gif) > 10000, f"the GIF is written: {os.path.getsize(gif) if os.path.isfile(gif) else 0} bytes")
    check(panel.open_btn.isVisible() and "Saved" in panel.info.text.text(), "the panel says where it went")
    try:
        from PIL import Image

        im = Image.open(gif)
        n = getattr(im, "n_frames", 1)
        durs = []
        for i in range(n):
            im.seek(i)
            durs.append(im.info.get("duration"))
        check(n == count, f"the GIF has every frame: {n} of {count}")
        check(set(durs) == {40}, f"every GIF frame lasts 40 ms: {sorted(set(durs))}")
        check(im.info.get("loop") == 0, "the GIF loops for ever")
        im.seek(0)
        im.convert("RGB").save(os.path.join(SHOTS, "gif_frame0.png"))
        im.seek(n // 2)
        rgb = im.convert("RGB")
        rgb.save(os.path.join(SHOTS, "gif_frame_mid.png"))
        check(rgb.size == (960, 960 * view.getSize()[1] // view.getSize()[0] // 2 * 2) or rgb.size[0] == 960,
              f"the GIF is 960 wide: {rgb.size}")
    except ImportError:
        log("no Pillow: GIF frames not counted")

    after = draw_styles(root)
    check(before == after, f"line widths are put back: {before[:6]} … / {after[:6]} …")
    check((vp._timer is not None and vp._timer.isActive()) == timer_was, "the live animation plays on")
    check(vp.root.getNumChildren() >= 1, "the plot is drawn again")

    # -- MP4, best quality, through the same panel -------------------------------------------
    panel.format.buttons["MP4"].setChecked(True)
    pump(0.2)
    mp4 = os.path.join(SHOTS, "tee.mp4")
    panel.path.setText(mp4)
    panel.size.setCurrentIndex(panel.size.findData(1280))
    panel.fps.setCurrentIndex(panel.fps.findData(60))
    panel.quality.setCurrentText("Best")
    pump(0.2)
    secs = panel.length.value()
    t = time.time()
    panel._export()
    log("mp4:", time.time() - t, "s;", panel.info.text.text())
    ff = AX.ffmpeg_path()
    if os.path.isfile(mp4) and ff:
        frames, dur, w, h = probe(ff, mp4)
        count, dt, loops = AX.plan(1.0, secs, 60)
        log("mp4 probe", frames, dur, w, h, "expected", count, count * dt)
        check(w == 1280 and h % 2 == 0, f"the MP4 is 1280 wide, even height: {w} × {h}")
        check(frames == count and abs(dur - count / 60) < 0.1, f"the MP4 lasts whole loops: {frames} frames, {dur:.2f} s")
        subprocess.run([ff, "-v", "error", "-y", "-ss", "1.0", "-i", mp4, "-frames:v", "1",
                        os.path.join(SHOTS, "mp4_frame.png")])
    else:
        check(False, "the MP4 is written")

    # -- stop part way --------------------------------------------------------------------
    panel.format.buttons["GIF"].setChecked(True)
    stopped = os.path.join(SHOTS, "stopped.gif")
    panel.path.setText(stopped)
    real = panel._progress

    def stop_soon(done, total, text):
        if done == 3:
            panel._stop = True
        real(done, total, text)

    panel._progress = stop_soon
    panel._export()
    check(not os.path.isfile(stopped) and "Stopped" in panel.info.text.text(), "Close part way stops the export")
    check(draw_styles(root) == before, "a stopped export puts the scene back too")
    panel._progress = real
    names = doc.UndoNames
    FreeCADGui.Control.closeDialog()
    pump(0.3)
    check(not any(n.startswith("Edit ") for n in names), f"looking and exporting leave no undo steps: {names[:3]}")


def go():
    try:
        main()
    except Exception:  # noqa: BLE001
        log(traceback.format_exc())
        FAILS.append("exception")
    log("FAILS:", FAILS)
    LOG.close()
    os._exit(0)


QtCore.QTimer.singleShot(1500, go)
