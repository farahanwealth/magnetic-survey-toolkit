"""Figure: the Pea Ridge anomaly and the inverted models with the orebody mapped in the mine.

Usage:  python pr_figure.py <work dir> <output.png>

<work dir> holds results.json and proj/ written by pr_pipeline.py. The ore outline comes
from ore_outline.json next to this script; it was not used by the inversion.
"""

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import Polygon, Rectangle  # noqa: E402

from magsurvey.project import Project  # noqa: E402
from magsurvey.viz.maps import DEFAULT_CMAP  # noqa: E402
from magsurvey.viz.volumes import default_cmap  # noqa: E402

if len(sys.argv) != 3:
    sys.exit(__doc__)
OUT, PNG = Path(sys.argv[1]), Path(sys.argv[2])
R = json.loads((OUT / "results.json").read_text(encoding="utf-8"))
ORE = np.array(json.loads((Path(__file__).parent / "ore_outline.json").read_text(encoding="utf-8"))["xy"], float)
p = Project.open(OUT / "proj")
models = [p.get(i) for i, e in p.dataset_entries().items() if e["kind"] == "volume"]
by_error = {round(m.meta.extra["data_error_nT"], 1): m for m in models}
default = by_error[round(R["inversions"]["default"]["data_error_nT"], 1)]
measured = by_error[round(R["inversions"]["measured error"]["data_error_nT"], 1)]
grid = p.get(default.meta.provenance.parents[0])
A, B = np.array(R["profile"]["A"]), np.array(R["profile"]["B"])
c = np.array([670787.0, 4221392.0])
INK, SEEN = "#222222", "#111111"
BOX = {"fc": "white", "ec": "none", "alpha": 0.9, "pad": 1.5}

plt.rcParams.update({"font.size": 8, "axes.titlesize": 9, "axes.linewidth": 0.6, "xtick.major.width": 0.6,
                     "ytick.major.width": 0.6, "axes.edgecolor": "#555555", "text.color": INK})
fig, ax = plt.subplots(2, 2, figsize=(7.4, 6.9), layout="constrained")


def km(xy):
    return (np.asarray(xy, float) - c) / 1000.0


def draw_map(a, g, cmap, vmin, vmax, title, unit, half):
    x, y = (g.x - c[0]) / 1000, (g.y - c[1]) / 1000
    m = a.pcolormesh(x, y, g.values, cmap=cmap, vmin=vmin, vmax=vmax, shading="nearest", rasterized=True)
    a.add_patch(Polygon(km(ORE), closed=True, fill=False, ec=SEEN, lw=1.1))
    a.set(xlim=(-half, half), ylim=(-half, half), aspect="equal", xlabel="km east of the ore", ylabel="km north of the ore")
    a.set_title(title, loc="left")
    fig.colorbar(m, ax=a, shrink=0.85, label=unit)


v = grid.values
draw_map(ax[0, 0], grid, DEFAULT_CMAP, np.nanpercentile(v, 1), np.nanpercentile(v, 99.8), "a  Magnetic anomaly", "nT", 2.5)
t = np.array([-1, 1]) * 2.2
d = (B - A) / np.hypot(*(B - A))
ax[0, 0].plot(t * d[0], t * d[1], color=SEEN, lw=0.9, ls=(0, (4, 2)))
for s, k in ((-1, "S"), (1, "N")):
    ax[0, 0].annotate(k, 2.33 * s * d, ha="center", va="center", fontsize=8, color=SEEN, bbox=BOX)
top = float(max(default.values.max(), measured.values.max()))
cm = default_cmap(measured)
k = measured.layer_at(754.0)
e = measured.depth_edges
draw_map(ax[0, 1], measured.layer(k), cm, 0, top, f"b  Model, {e[k]:.0f}–{e[k + 1]:.0f} m deep", "susceptibility (SI)", 2.5)
ax[0, 1].annotate("ore mapped in the mine\nat 754 m depth", km(ORE)[ORE[:, 1].argmax()], xytext=(-0.15, 1.55), ha="center",
                  fontsize=8, color=SEEN, arrowprops={"arrowstyle": "-", "lw": 0.8, "color": "white"}, bbox=BOX)

s = np.linspace(-2500, 2500, 201)
for a, vol, name in ((ax[1, 0], default, "c  Section, assumed error"), (ax[1, 1], measured, "d  Section, measured error")):
    sec = np.array([vol.layer(i).sample(c[0] + s * d[0], c[1] + s * d[1]) for i in range(vol.nz)])
    edges = np.r_[s - 12.5, s[-1] + 12.5] / 1000
    m = a.pcolormesh(edges, vol.depth_edges, sec, cmap=cm, vmin=0, vmax=top, rasterized=True)
    for z0, z1, ls in ((450, 975, "-"), (975, 1500, (0, (3, 2)))):  # drilled; below that from a published model
        a.add_patch(Rectangle((-0.048, z0), 0.096, z1 - z0, fill=False, ec=SEEN, lw=1.1, ls=ls))
    a.set(xlim=(-2.5, 2.5), ylim=(4000, 0), xlabel="km along the dashed line, south to north", ylabel="depth (m)")
    a.set_title(f"{name}, {vol.meta.extra['data_error_nT']:.0f} nT", loc="left")
    fig.colorbar(m, ax=a, shrink=0.85, label="susceptibility (SI)")
for a in ax[1]:
    a.annotate("real ore", (-0.05, 600), xytext=(-2.3, 600), ha="left", va="center", fontsize=8, color=SEEN,
               arrowprops={"arrowstyle": "-", "lw": 0.8, "color": "white"}, bbox=BOX)
fig.savefig(PNG, dpi=170)
print("written", PNG)
