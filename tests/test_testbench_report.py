import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from testbench.synth import generate_one  # noqa: E402


def test_thumbnail_png(tmp_path):
    from testbench.report.render import render_step

    t = generate_one(0, 2, tmp_path)
    png = tmp_path / "t.png"
    render_step(str(tmp_path / "parts" / t["step_file"]), str(png), 160, 120)
    data = png.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 500
    import numpy as np

    from testbench.report.render import rasterize, tessellate
    from build123d import import_step

    img = rasterize(*tessellate(import_step(str(tmp_path / "parts" / t["step_file"]))), 80, 60)
    assert (img[..., 3] > 0).mean() > 0.2  # the part fills a fair share of the frame
    assert np.unique(img[..., 0][img[..., 3] > 0]).size > 3  # shaded, not flat


def test_gallery_without_run(tmp_path):
    from testbench.report.build import build

    for i in range(3):
        generate_one(i, 2, tmp_path / "synth")
    html = Path(build(tmp_path / "synth", workers=1)).read_text(encoding="utf-8")
    assert "TB-PLT-020000" in html and "No end-to-end run yet" in html
