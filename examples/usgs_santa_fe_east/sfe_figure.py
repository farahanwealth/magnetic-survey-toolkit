"""Figure: the toolkit's final Santa Fe East grid, the USGS published grid, and their difference.

Usage:  python sfe_figure.py <work dir> <output.png>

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
ours, usgs = p.get(R["ids"]["final"]), p.get(R["ids"]["usgs"])

# common nodes (same 50 m lattice; checked in sfe_pipeline.compare)
ox, oy = int(round((usgs.x0 - ours.x0) / ours.dx)), int(round((usgs.y0 - ours.y0) / ours.dy))
ia, ja, ib, jb = max(0, oy), max(0, ox), max(0, -oy), max(0, -ox)
ny, nx = min(ours.ny - ia, usgs.ny - ib), min(ours.nx - ja, usgs.nx - jb)
va = ours.values[ia:ia + ny, ja:ja + nx]
vb = usgs.values[ib:ib + ny, jb:jb + nx]
both = np.isfinite(va) & np.isfinite(vb)
c = float(np.median((va - vb)[both]))
diff = np.where(both, va - vb - c, np.nan)
x0, y0 = ours.x0 + ja * ours.dx, ours.y0 + ia * ours.dy
ext = [(x0 - ours.dx / 2) / 1e3, (x0 + (nx - 0.5) * ours.dx) / 1e3,
       (y0 - ours.dy / 2) / 1e3, (y0 + (ny - 0.5) * ours.dy) / 1e3]

lo, hi = np.percentile(vb[np.isfinite(vb)], [1, 99])
dlim = 15.0
plt.rcParams.update({"font.size": 8, "axes.titlesize": 9, "axes.linewidth": 0.6, "xtick.major.width": 0.6,
                     "ytick.major.width": 0.6, "axes.edgecolor": "#555555", "xtick.color": "#333333",
                     "ytick.color": "#333333"})
fig, axes = plt.subplots(1, 3, figsize=(7.2, 9.6), sharey=True, layout="constrained")
kw = dict(origin="lower", extent=ext, interpolation="nearest", aspect="equal")
im1 = axes[0].imshow(va - c, cmap="cividis", vmin=lo, vmax=hi, **kw)
axes[1].imshow(vb, cmap="cividis", vmin=lo, vmax=hi, **kw)
im3 = axes[2].imshow(diff, cmap="coolwarm", vmin=-dlim, vmax=dlim, **kw)
axes[0].set_title(f"This toolkit\n(final grid − {c:.1f} nT)")
axes[1].set_title("USGS published grid\n(sfemag.gxf)")
axes[2].set_title(f"Difference\n(toolkit − USGS − {c:.1f} nT)")
for ax in axes:
    ax.set_xlabel("Easting (km)")
    ax.tick_params(length=3)
axes[0].set_ylabel("Northing (km), NAD27 / UTM zone 13N")
fig.colorbar(im1, ax=axes[:2], orientation="horizontal", fraction=0.025, pad=0.01, extend="both",
             label="Total-field anomaly (nT)")
fig.colorbar(im3, ax=axes[2], orientation="horizontal", fraction=0.025, pad=0.01, extend="both",
             label="Difference (nT)")
d = diff[np.isfinite(diff)]
fig.suptitle("Santa Fe East helicopter survey, December 2005: end-to-end processing compared with the USGS grid",
             fontsize=9)
fig.text(0.5, -0.005, f"{d.size:,} common nodes; difference std {d.std():.2f} nT, correlation "
         f"{np.corrcoef(va[both], vb[both])[0, 1]:.4f}. Data: Bankey et al. (2006), USGS Open-File Report "
         "2006-1170.", ha="center", va="top", fontsize=7.5, color="#333333")
fig.savefig(PNG, dpi=110, bbox_inches="tight", facecolor="white")
print(PNG, f"constant {c:.3f}", f"diff std {d.std():.3f}", f"n {d.size}")
