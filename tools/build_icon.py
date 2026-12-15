#!/usr/bin/env python3
"""Build a multi-size Windows ICO from the supplied RGBA Bandcamp logo."""

import argparse
import struct
import zlib
from pathlib import Path


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
ICON_SIZES = (256, 128, 64, 48, 32, 16)


def _read_rgba_png(path):
    data = path.read_bytes()
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("Input must be a PNG file.")

    offset = len(PNG_SIGNATURE)
    compressed = bytearray()
    dimensions = None
    while offset < len(data):
        length = struct.unpack_from(">I", data, offset)[0]
        kind = data[offset + 4:offset + 8]
        chunk = data[offset + 8:offset + 8 + length]
        offset += length + 12
        if kind == b"IHDR":
            width, height, depth, color_type, compression, filtering, interlace = struct.unpack(">IIBBBBB", chunk)
            if (depth, color_type, compression, filtering, interlace) != (8, 6, 0, 0, 0):
                raise ValueError("Expected an 8-bit, non-interlaced RGBA PNG.")
            dimensions = (width, height)
        elif kind == b"IDAT":
            compressed.extend(chunk)
        elif kind == b"IEND":
            break

    if dimensions is None:
        raise ValueError("PNG is missing its image header.")
    width, height = dimensions
    raw = zlib.decompress(compressed)
    stride = width * 4
    pixels = bytearray(height * stride)
    previous = bytearray(stride)
    raw_offset = 0

    for y in range(height):
        filter_type = raw[raw_offset]
        raw_offset += 1
        scanline = bytearray(raw[raw_offset:raw_offset + stride])
        raw_offset += stride
        for i in range(stride):
            left = scanline[i - 4] if i >= 4 else 0
            above = previous[i]
            upper_left = previous[i - 4] if i >= 4 else 0
            if filter_type == 1:
                scanline[i] = (scanline[i] + left) & 255
            elif filter_type == 2:
                scanline[i] = (scanline[i] + above) & 255
            elif filter_type == 3:
                scanline[i] = (scanline[i] + ((left + above) // 2)) & 255
            elif filter_type == 4:
                estimate = left + above - upper_left
                distances = (abs(estimate - left), abs(estimate - above), abs(estimate - upper_left))
                predictor = left if distances[0] <= min(distances[1:]) else (
                    above if distances[1] <= distances[2] else upper_left
                )
                scanline[i] = (scanline[i] + predictor) & 255
            elif filter_type != 0:
                raise ValueError(f"Unsupported PNG filter: {filter_type}")
        pixels[y * stride:(y + 1) * stride] = scanline
        previous = scanline
    return width, height, pixels


def _resize_rgba(width, height, pixels, size):
    output = bytearray(size * size * 4)
    for y in range(size):
        source_y = (y + 0.5) * height / size - 0.5
        y0 = max(0, min(height - 1, int(source_y)))
        y1 = min(height - 1, y0 + 1)
        fy = max(0.0, min(1.0, source_y - y0))
        for x in range(size):
            source_x = (x + 0.5) * width / size - 0.5
            x0 = max(0, min(width - 1, int(source_x)))
            x1 = min(width - 1, x0 + 1)
            fx = max(0.0, min(1.0, source_x - x0))
            samples = (
                (pixels[(y0 * width + x0) * 4:(y0 * width + x0) * 4 + 4], (1 - fx) * (1 - fy)),
                (pixels[(y0 * width + x1) * 4:(y0 * width + x1) * 4 + 4], fx * (1 - fy)),
                (pixels[(y1 * width + x0) * 4:(y1 * width + x0) * 4 + 4], (1 - fx) * fy),
                (pixels[(y1 * width + x1) * 4:(y1 * width + x1) * 4 + 4], fx * fy),
            )
            target = (y * size + x) * 4
            for channel in range(4):
                output[target + channel] = round(sum(sample[channel] * weight for sample, weight in samples))
    return output


def _png_chunk(kind, content):
    return struct.pack(">I", len(content)) + kind + content + struct.pack(">I", zlib.crc32(kind + content) & 0xFFFFFFFF)


def _encode_png(size, pixels):
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    scanlines = b"".join(
        b"\x00" + pixels[y * size * size * 4:(y + 1) * size * size * 4]
        for y in range(size)
    )
    return (
        PNG_SIGNATURE
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(scanlines, 9))
        + _png_chunk(b"IEND", b"")
    )


def build_icon(source, destination):
    width, height, pixels = _read_rgba_png(source)
    if width != height:
        raise ValueError("The logo must be square.")

    images = [
        (size, _encode_png(size, _resize_rgba(width, height, pixels, size)))
        for size in ICON_SIZES
    ]
    directory = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    offset = 6 + 16 * len(images)
    for size, image in images:
        dimension = 0 if size == 256 else size
        directory.extend(struct.pack(
            "<BBBBHHII",
            dimension, dimension, 0, 0, 1, 32, len(image), offset
        ))
        offset += len(image)
    destination.write_bytes(bytes(directory) + b"".join(image for _, image in images))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build_icon(args.source, args.destination)


if __name__ == "__main__":
    main()
