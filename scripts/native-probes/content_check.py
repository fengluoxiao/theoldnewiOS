"""Reject empty screenshot interiors. A nonempty crop is not a UI verdict."""
from pathlib import Path
import struct
import subprocess
import tempfile


def measure(image, region):
    # sips emits bottom-up or top-down, padded, BGR(A) bitmap rows.
    if len(image) < 54 or image[:2] != b'BM':
        raise ValueError('Missing bitmap header')
    offset, header, width, height, planes, bits, codec = struct.unpack_from('<IIiiHHI', image, 10)
    if (header < 40 or offset < 14 + header or width <= 0 or not height or planes != 1
            or (bits, codec) not in ((24, 0), (32, 0), (32, 3))):
        raise ValueError('Unsupported bitmap layout')
    stride = ((width * bits + 31) // 32) * 4
    if offset + stride * abs(height) > len(image):
        raise ValueError('Incomplete screenshot')
    x0, y0, x1, y1 = region
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError('Invalid normalized content region')
    left, right = int(x0*width), int(x1*width)
    top, bottom = int(y0*abs(height)), int(y1*abs(height))
    if right-left < 16 or bottom-top < 16:
        raise ValueError('Insufficient content samples')
    # Count contrasting horizontal edges in multiple rows. A solid splash,
    # separator or smooth background should not be mistaken for loaded text.
    rows = edges = 0
    dark_height = max_dark_height = 0
    min_bar_width = max(16, (right-left)//9)
    step = bits // 8
    for y in range(top, bottom):
        row = offset + (y if height < 0 else height-1-y) * stride
        count = dark_run = widest = 0
        for i in range(row+(left+1)*step, row+right*step, step):
            if max(image[i:i+3]) < 12:
                dark_run += 1
                widest = max(widest, dark_run)
            else:
                dark_run = 0
            if any(abs(image[i+c]-image[i+c-step]) >= 22 for c in range(3)):
                count += 1
        dark_height = dark_height + 1 if widest >= min_bar_width else 0
        max_dark_height = max(max_dark_height, dark_height)
        edges += count
        rows += count >= 3
    return dict(edges=edges, textured_rows=rows, height=bottom-top, width=right-left,
                black_bar=max_dark_height >= max(5, (bottom-top)//50),
                nonblank=rows >= max(4, (bottom-top)//40))


def final_content(folder, attempts, seconds, region):
    attempt = next((a for a in attempts if a['planned_seconds'] == seconds and a['captured']), None)
    if not attempt:
        return dict(nonblank=False, error='Final screenshot missing')
    with tempfile.TemporaryDirectory() as tmp:
        bitmap = Path(tmp)/'frame.bmp'
        try:
            subprocess.run(['sips', '-Z', '640', '-s', 'format', 'bmp',
                            str(folder/attempt['file']), '--out', str(bitmap)],
                           check=True, capture_output=True, timeout=20)
            return dict(file=attempt['file'], region=region, **measure(bitmap.read_bytes(), region))
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            return dict(nonblank=False, error=str(error))
