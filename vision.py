"""Read a chess position from an image of a board (numpy only).

The piece set is learned from a screenshot of the starting position, so any
board theme works. Squares are returned in screen order: row 0 is the top row.
"""
from __future__ import annotations

import os

import numpy as np

SIZE = 48              # every square is resampled to SIZE x SIZE
MARGIN = 0.09          # outer part of a square that is ignored (grid lines, coordinates)
ARROW_PAD = 0.05       # extra border, in squares, ignored around our own arrow
OFFSETS = MARGIN + (np.arange(SIZE) + 0.5) / SIZE * (1 - 2 * MARGIN)  # sample points
FOREGROUND_DIST = 20   # smallest RGB distance from the square colour that counts as piece
NOISY_DIST = 60        # the most that textured (wooden) squares may raise it to
GRAIN_FACTOR = 2.0
OCCUPIED_SHARE = 0.04  # share of foreground pixels that means "there is a piece"

BACK_RANK = "RNBQKBNR"


def split_squares(board_img: np.ndarray) -> list[np.ndarray]:
    """Cut an (H, W, 3) board image into 64 cropped, equally sized squares."""
    h, w = board_img.shape[:2]
    squares = []
    for row in range(8):
        ys = np.minimum(((row + OFFSETS) * h / 8).astype(int), h - 1)
        for col in range(8):
            xs = np.minimum(((col + OFFSETS) * w / 8).astype(int), w - 1)
            squares.append(board_img[np.ix_(ys, xs)].astype(np.float32))
    return squares


def arrow_polygon(
    start: tuple[int, int], end: tuple[int, int], width: float = 1.0, pad: float = 0.0
) -> np.ndarray:
    """Outline of a move arrow between two (row, col) screen cells.

    Returns 7 (x, y) points measured in squares from the board's top left corner.
    The overlay paints this shape and the reader ignores it, so both use this.
    """
    a = np.array([start[1] + 0.5, start[0] + 0.5])
    b = np.array([end[1] + 0.5, end[0] + 0.5])
    along = (b - a) / np.linalg.norm(b - a)
    across = np.array([-along[1], along[0]])
    tail = a + along * (0.2 - pad)        # leaves most of the moving piece visible
    neck = b - along * (0.38 + pad)
    tip = b + along * pad
    shaft, head = across * (0.07 * width + pad), across * (0.2 * width + pad)
    return np.array([
        tail + shaft, neck + shaft, neck + head, tip, neck - head, neck - shaft, tail - shaft,
    ])


def inside(polygon: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Which of the grid points (ys x xs) lie inside the polygon."""
    x, y = np.meshgrid(xs, ys)
    result = np.zeros(x.shape, dtype=bool)
    for (x1, y1), (x2, y2) in zip(polygon, np.roll(polygon, -1, axis=0)):
        if y1 != y2:
            result ^= ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
    return result


def border(a: np.ndarray) -> np.ndarray:
    return np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])


def grain_threshold(squares: list[np.ndarray]) -> float:
    """How far from the square colour a pixel must be to count as piece.

    Flat boards need a low value (white pieces are close to cream squares),
    wooden ones a higher one. Judged on the borders of the plainer squares.
    """
    spreads = []
    for square in squares:
        ring = border(square)
        spreads.append(np.percentile(np.linalg.norm(ring - np.median(ring, axis=0), axis=1), 95))
    noise = float(np.percentile(spreads, 40))
    return min(max(GRAIN_FACTOR * noise, FOREGROUND_DIST), NOISY_DIST)


def features(square: np.ndarray, threshold: float, visible: np.ndarray | None = None) -> np.ndarray:
    """Background-independent description: piece silhouette and its brightness."""
    ring = border(square)
    if visible is not None and border(visible).sum() >= SIZE // 4:
        ring = ring[border(visible)]
    background = np.median(ring, axis=0)
    mask = (np.linalg.norm(square - background, axis=2) > threshold).astype(np.float32)
    gray = square @ np.array([0.299, 0.587, 0.114], dtype=np.float32) / 255
    return np.stack([mask, gray * mask])


def brightness(feat: np.ndarray, visible: np.ndarray | None = None) -> float:
    """Average lightness of the piece's pixels (0 to 1)."""
    mask, gray = (feat[0], feat[1]) if visible is None else (feat[0][visible], feat[1][visible])
    return float(gray.sum() / max(mask.sum(), 1))


def is_occupied(feat: np.ndarray, visible: np.ndarray | None = None) -> bool:
    mask = feat[0] if visible is None else feat[0][visible]
    return mask.size > 0 and float(mask.mean()) > OCCUPIED_SHARE


class PieceSet:
    def __init__(self, templates: np.ndarray, symbols: list[str], flipped: bool):
        self.templates = templates  # (N, 2, SIZE, SIZE)
        self.symbols = symbols
        self.flipped = flipped      # True when Black is at the bottom
        self.worst = 0.0            # poorest template match in the last read
        self.white = np.array([symbol.isupper() for symbol in symbols])
        shades = np.array([brightness(t) for t in templates])
        # Lighter than this is a white piece, darker a black one.
        self.boundary = float(shades[self.white].mean() + shades[~self.white].mean()) / 2

    @classmethod
    def calibrate(cls, board_img: np.ndarray) -> "PieceSet":
        """Learn the pieces from a board that shows the starting position."""
        squares = split_squares(board_img)
        threshold = grain_threshold(squares)
        feats = [features(s, threshold) for s in squares]
        for i, feat in enumerate(feats):
            if is_occupied(feat) != (i // 8 in (0, 1, 6, 7)):
                raise ValueError(
                    "This doesn't look like the starting position. Check that the "
                    "selected area is exactly the 8x8 board and no game has begun."
                )

        def brightness(indices) -> float:
            return float(np.mean([feats[i][1].sum() / feats[i][0].sum() for i in indices]))

        flipped = brightness(range(0, 16)) > brightness(range(48, 64))
        top, bottom = ("P", "p") if flipped else ("p", "P")
        back = BACK_RANK[::-1] if flipped else BACK_RANK
        case_top = str.upper if flipped else str.lower
        case_bottom = str.lower if flipped else str.upper

        symbols = (
            [case_top(c) for c in back] + [top] * 8
            + [bottom] * 8 + [case_bottom(c) for c in back]
        )
        used = list(range(16)) + list(range(48, 64))
        return cls(np.stack([feats[i] for i in used]), symbols, flipped)

    def read(self, board_img: np.ndarray, arrows=()) -> list[str | None]:
        """Return 64 piece symbols (or None) in screen order.

        `arrows` lists the (start, end, width) of arrows currently drawn on the board.
        """
        covered = [arrow_polygon(*arrow, pad=ARROW_PAD) for arrow in arrows]
        result: list[str | None] = []
        self.worst = 0.0
        squares = split_squares(board_img)
        threshold = grain_threshold(squares)
        for i, square in enumerate(squares):
            visible = np.ones((SIZE, SIZE), dtype=bool)
            row, col = divmod(i, 8)
            for polygon in covered:
                visible &= ~inside(polygon, col + OFFSETS, row + OFFSETS)
            feat = features(square, threshold, visible)
            if not is_occupied(feat, visible):
                result.append(None)
                continue
            distance = (np.abs(self.templates - feat) * visible).mean(axis=(1, 2, 3))
            # Colour is decided by lightness, which is far more reliable than shape.
            same_colour = self.white == (brightness(feat, visible) > self.boundary)
            distance = np.where(same_colour, distance, np.inf)
            result.append(self.symbols[int(distance.argmin())])
            self.worst = max(self.worst, float(distance.min()))
        return result

    def save(self, path, region) -> None:
        temporary = f"{path}.tmp.npz"  # replaced in one step, so never half-written
        np.savez_compressed(
            temporary, templates=self.templates, symbols=np.array(self.symbols),
            flipped=self.flipped, region=np.array(region),
        )
        os.replace(temporary, path)

    @classmethod
    def load(cls, path):
        with np.load(path) as data:
            pieces = cls(data["templates"], [str(s) for s in data["symbols"]], bool(data["flipped"]))
            return pieces, [int(v) for v in data["region"]]


def snap_to_grid(img: np.ndarray, x: int, y: int, size: int) -> tuple[int, int, int]:
    """Refine a hand-drawn square selection so it lines up with the board's grid.

    `img` is a screenshot that includes some space around the selection.
    Returns (x, y, size) in the image's pixel coordinates.
    """
    gray = img.astype(np.float32).mean(axis=2)
    h, w = gray.shape
    edge_x = np.zeros(w)
    edge_x[1:] = np.abs(np.diff(gray[max(y, 0):y + size], axis=1)).mean(axis=0)
    edge_y = np.zeros(h)
    edge_y[1:] = np.abs(np.diff(gray[:, max(x, 0):x + size], axis=0)).mean(axis=1)

    reach = max(size // 16, 2)
    best, best_score = (x, y, size), -1.0
    for s in range(size - reach, size + reach + 1):
        lines = np.round(np.arange(9) * s / 8).astype(int)

        def best_origin(profile, start):
            origins = np.arange(max(start - reach, 0), min(start + reach, len(profile) - s - 1) + 1)
            if len(origins) == 0:
                return start, 0.0
            scores = profile[origins[:, None] + lines].sum(axis=1)
            i = int(scores.argmax())
            return int(origins[i]), float(scores[i])

        bx, sx = best_origin(edge_x, x)
        by, sy = best_origin(edge_y, y)
        if sx + sy > best_score:
            best, best_score = (bx, by, s), sx + sy
    return best
