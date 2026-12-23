"""Writes the application's icon, which is drawn in code, to an .ico file."""

import struct
import sys

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication

from taskhub.ui.icon import draw_icon

_SIZES = (16, 24, 32, 48, 64, 128, 256)


def main(path: str) -> None:
    app = QGuiApplication([])  # noqa: F841 (drawing needs it to exist)
    images = []
    for size in _SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        draw_icon(size).save(buffer, "PNG")
        images.append(buffer.data().data())

    # An .ico file is a header, one 16-byte entry per image, then the images.
    offset = 6 + 16 * len(images)
    entries = b""
    for size, image in zip(_SIZES, images):
        entries += struct.pack(
            "<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(image), offset
        )
        offset += len(image)
    with open(path, "wb") as file:
        file.write(struct.pack("<HHH", 0, 1, len(images)) + entries + b"".join(images))


if __name__ == "__main__":
    main(sys.argv[1])
