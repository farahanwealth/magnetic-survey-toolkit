"""Draw the application icon (packaging/magsurvey.ico) from the toolkit's own logo.

Usage: python packaging/make_icon.py
"""

import io
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from magsurvey.gui.icons import brand_pixmap  # noqa: E402

app = QApplication.instance() or QApplication([])
images = []
for size in (16, 24, 32, 48, 64, 128, 256):
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    brand_pixmap(size, "#38BFC4", "#E4E9EE", background="#0E1318", ratio=1.0).save(buf, "PNG")
    images.append(Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA"))
out = Path(__file__).with_name("magsurvey.ico")
images[-1].save(out, format="ICO", sizes=[im.size for im in images], append_images=images[:-1])
print(out, out.stat().st_size, "bytes")
