"""Euler deconvolution and THD-maxima edge detection on synthetic sources."""

import numpy as np
import pytest

from magsurvey.interpretation.edges import gradient_maxima
from magsurvey.interpretation.euler import euler_deconvolution
from magsurvey.modelling import Block, InducingField, Magnetization, Sphere, synthetic_grid
from magsurvey.transforms.derivatives import total_horizontal_derivative


def test_euler_recovers_sphere_depth():
    """Sphere (SI = 3) at 250 m depth: solutions close to the source must give its
    depth within 10 % (tolerance justified in docs/VALIDATION.md)."""
    src = [Sphere(east=2000, north=2000, depth=250, radius=60, magnetization=Magnetization(0.05))]
    g = synthetic_grid(src, InducingField(50000, 60, 10), x0=0, y0=0, nx=201, ny=201, dx=20)
    df, info = euler_deconvolution(g.values, g.x0, g.y0, g.dx, g.dy, structural_index=3, window=15)
    acc = df[df.accepted]
    near = acc[np.hypot(acc.x - 2000, acc.y - 2000) < 100]
    assert len(near) >= 3
    assert np.median(near.depth_below_datum) == pytest.approx(250, rel=0.10)


def test_euler_depth_scales_with_structural_index():
    src = [Sphere(east=2000, north=2000, depth=250, radius=60, magnetization=Magnetization(0.05))]
    g = synthetic_grid(src, InducingField(50000, 90, 0), x0=0, y0=0, nx=201, ny=201, dx=20)
    d = {}
    for si in (2, 3):
        df, _ = euler_deconvolution(g.values, g.x0, g.y0, g.dx, g.dy, structural_index=si, window=15,
                                    max_depth_error=1.0)
        near = df[np.hypot(df.x - 2000, df.y - 2000) < 100]
        d[si] = np.median(near.depth_below_datum)
    assert d[2] < d[3]  # wrong (smaller) index -> shallower depth


def test_thd_maxima_trace_block_edges_on_rtp_data():
    """For a vertical-sided block with vertical field/magnetisation (RTP case), THD
    maxima lie near the block edges (Blakely & Simpson 1986)."""
    blk = Block(east=2000, north=2000, length=1200, width=800, depth_top=50, depth_bottom=2000, strike=0,
                magnetization=Magnetization(0.02))
    g = synthetic_grid([blk], InducingField(50000, 90, 0), x0=0, y0=0, nx=201, ny=201, dx=20)
    thd, _ = total_horizontal_derivative(g.values, 20, 20)
    df = gradient_maxima(thd, 0, 0, 20, 20, min_directions=2, min_value=np.percentile(thd, 90))
    # distance of each maximum from the rectangle boundary x in [1600, 2400], y in [1400, 2600]
    dx = np.minimum(np.abs(df.x - 1600), np.abs(df.x - 2400))
    dy = np.minimum(np.abs(df.y - 1400), np.abs(df.y - 2600))
    inside_band_x = (df.y > 1450) & (df.y < 2550)
    inside_band_y = (df.x > 1650) & (df.x < 2350)
    d = np.where(inside_band_x & ~inside_band_y, dx, np.where(inside_band_y & ~inside_band_x, dy, np.minimum(dx, dy)))
    assert len(df) > 50
    assert np.median(d) < 40.0  # within 2 cells of the true edge
