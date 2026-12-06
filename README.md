# Solid Flow

A flow simulation workbench for FreeCAD, built on [OpenFOAM](https://www.openfoam.com).

![Solid Flow](docs/flow.gif)

## Features

- **Internal and external flow**: flow through a part, or around it in a virtual wind tunnel
- **Laminar and turbulent**: k-ω SST, k-ε (standard, realizable, RNG), Spalart–Allmaras, LES, DES
- **Steady or transient**: inlets can ramp, follow a sine, follow a table or pulse
- **Heat transfer**: forced and natural convection, and conduction through solid bodies (conjugate)
- **Particles**: injected from a face or a nozzle, with a size distribution, walls that catch or bounce them, and charged particles and walls; reports where the mass ends up
- **Concentration**: a passive scalar such as dye, gas or smoke
- **Porous media and rotating regions**: filters and honeycombs, fans and impellers (MRF)
- **Goals**: pressure drop, flow rate, force, torque, drag and lift, temperature, concentration; the run stops when the goals converge
- **Meshing**: one slider, local refinement, a mesh preview with a quality report, and a mesh independence check
- **Results**: cut plots, surface plots, isosurfaces, animated flow trajectories, probes, XY plots, a goal table
- **Export**: PDF report, plot images, GIF or MP4 animation, open in ParaView
- **Compare**: clone studies, compare them side by side, and run parameter sweeps
- **Headless**: a command-line runner and a Python API

## Install

1. Clone into FreeCAD's `Mod` folder, then restart FreeCAD:
   - Linux: `~/.local/share/FreeCAD/v1-1/Mod/`
   - Windows: `%APPDATA%\FreeCAD\v1-1\Mod\`

   ```sh
   git clone https://github.com/ryankembrey/SolidFlow
   ```
2. Switch to **Solid Flow**. The first time, the Dependencies dialog appears. It can install
   OpenFOAM for you without admin rights, or you can point it at an installation you already have.

**Requirements**
- FreeCAD 1.0 or newer.
- OpenFOAM v2306 or newer from openfoam.com. Versions v2412 to v2512 are tested.
- Linux, or Windows (the native build or WSL). macOS is not supported yet.

To try it, open **Flow ▸ Example: Tee Junction** and press Run.

## Command line

```sh
freecadcmd tools/solidflow_run.py --pass part.FCStd json=results.json
```

```python
from freecad.SolidFlow import api
for r in api.run_document(FreeCAD.openDocument("part.FCStd")):
    print(r.study, [(g.name, g.value, g.unit) for g in r.goals])
```

## Validation

| Case | Reference | Error |
|---|---|---|
| Laminar pipe | Hagen–Poiseuille | −1.9 % |
| Turbulent pipe, Re 20 000 (SST) | Blasius | +2.7 % |
| Cylinder drag, Re 40 | Dennis & Chang | +0.7 % |
| Sphere drag, Re 100 | Schiller & Naumann | +0.3 % |
| Heated cavity, Ra 10⁵ | de Vahl Davis | −0.5 % |
| Pipe heat transfer, constant flux | Nu = 48/11 | −2.7 % |
| Taylor–Couette torque (MRF) | exact | −2.5 % |
| Particle settling in a channel | exact | −6 % |

Each case is a script in `tests/`. CI runs them from `.github/workflows/tests.yml`.

## Licence

LGPL-2.1-or-later. See `LICENSE`.
