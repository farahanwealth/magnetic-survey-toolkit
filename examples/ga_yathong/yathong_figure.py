"""Figure: the toolkit's final Yathong grid, the contractor's final channel gridded the same way, and their difference.

Usage:  python yathong_figure.py <work dir> <output.png>

Both grids come from the same points with the same gridding parameters, so the
difference shows the processing (levelling and microlevelling), not the gridding.
Colour maps: cividis (sequential, readable with colour-vision deficiencies) for the
two grids, coolwarm (diverging, neutral at zero) for the difference.
"""

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from magsurvey.project import Project  # noqa: E402

if len(sys.argv) != 3:
    sys.exit(__doc__)
OUT, PNG = Path(sys.argv[1]), Path(sys.argv[2])
R = json.loads((OUT / "results.json").read_text())
p = Project.open(OUT / "proj")
ours, theirs = p.get(R["ids"]["final"]), p.get(R["ids"]["contractor_micro_grid"])
assert (ours.nx, ours.ny, ours.x0, ours.y0, ours.dx) == (theirs.nx, theirs.ny, theirs.x0, theirs.y0, theirs.dx)
va, vb = ours.values, theirs.values
both = np.isfinite(va) & np.isfinite(vb)
c = float(np.median((va - vb)[both]))
diff = np.where(both, va - vb - c, np.nan)
ext = [(ours.x0 - ours.dx / 2) / 1e3, (ours.x0 + (ours.nx - 0.5) * ours.dx) / 1e3,
       (ours.y0 - ours.dy / 2) / 1e3, (ours.y0 + (ours.ny - 0.5) * ours.dy) / 1e3]
lo, hi = np.percentile(vb[np.isfinite(vb)], [1, 99])
dlim = 2.0
plt.rcParams.update({"font.size": 8, "axes.titlesize": 9, "axes.linewidth": 0.6, "xtick.major.width": 0.6,
                     "ytick.major.width": 0.6, "axes.edgecolor": "#555555", "xtick.color": "#333333",
                     "ytick.color": "#333333"})
fig, axes = plt.subplots(1, 3, figsize=(7.4, 5.5), sharey=True, layout="constrained")
shift = f"{'−' if c >= 0 else '+'} {abs(c):.2f} nT"  # removes the constant level difference
kw = dict(origin="lower", extent=ext, interpolation="nearest", aspect="equal")
im1 = axes[0].imshow(va - c, cmap="cividis", vmin=lo, vmax=hi, **kw)
axes[1].imshow(vb, cmap="cividis", vmin=lo, vmax=hi, **kw)
im3 = axes[2].imshow(diff, cmap="coolwarm", vmin=-dlim, vmax=dlim, **kw)
axes[0].set_title(f"This toolkit: levelled and\nmicrolevelled ({shift})")
axes[1].set_title("Contractor's final channel\n(gridded the same way)")
axes[2].set_title(f"Difference\n(toolkit − contractor {shift})")
for ax in axes:
    ax.set_xlabel("Easting (km)")
    ax.tick_params(length=3)
axes[0].set_ylabel("Northing (km), GDA2020 / MGA zone 55")
fig.colorbar(im1, ax=axes[:2], orientation="horizontal", fraction=0.03, pad=0.01, extend="both",
             label="Total-field anomaly (nT)")
fig.colorbar(im3, ax=axes[2], orientation="horizontal", fraction=0.03, pad=0.01, extend="both",
             label="Difference (nT)")
d = diff[np.isfinite(diff)]
fig.suptitle("Yathong airborne survey, NSW, 2023 (24 million records):\nthe toolkit's levelling and microlevelling "
             "compared with the contractor's", fontsize=9)
fig.text(0.5, -0.005, f"{ours.dx:.0f} m cells; {d.size:,} common nodes; difference std {d.std():.2f} nT, "
         f"{np.mean(np.abs(d) <= 1):.1%} within 1 nT; correlation {np.corrcoef(va[both], vb[both])[0, 1]:.5f}. "
         "Data: Geoscience Australia, P5023 Yathong, eCat 149221.", ha="center", va="top", fontsize=7.5,
         color="#333333")
fig.savefig(PNG, dpi=110, bbox_inches="tight", facecolor="white")
print(PNG, f"constant {c:.3f}", f"diff std {d.std():.3f}", f"n {d.size}")
