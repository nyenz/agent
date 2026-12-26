"""Finding a small picture inside a bigger one, for buttons that have no name."""

from __future__ import annotations

import numpy as np

SURE_HERE, SURE_ANYWHERE = 0.80, 0.90
STEADY = 3.0  # a patch of one plain colour says nothing


def scores(have: np.ndarray, want: np.ndarray) -> np.ndarray:
    """How alike `want` is to every place in `have`: 1 is the same, whatever the brightness."""
    h, w = want.shape
    shape = (have.shape[0] + h - 1, have.shape[1] + w - 1)
    flat = want - want.mean()
    base = have - have.mean()
    size = [int(2 ** np.ceil(np.log2(n))) for n in shape]
    seen = np.fft.rfft2(base, size)
    cross = np.fft.irfft2(seen * np.conj(np.fft.rfft2(flat, size)), size)[: have.shape[0] - h + 1, : have.shape[1] - w + 1]

    def sums(a: np.ndarray) -> np.ndarray:
        s = np.pad(a.astype(np.float64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        return s[h:, w:] - s[:-h, w:] - s[h:, :-w] + s[:-h, :-w]

    spread = np.sqrt(np.maximum(sums(base * base) - sums(base) ** 2 / (h * w), 1e-6))
    out = cross / (spread * np.sqrt((flat * flat).sum()) + 1e-6)
    out[spread < STEADY * np.sqrt(h * w) / 2] = 0
    return out


def find(have: np.ndarray, want: np.ndarray, near: tuple[int, int] | None = None) -> tuple[int, int] | None:
    """The left top corner of `want` in `have`, or None. `near`: where it was before, which is believed sooner."""
    if want.std() < STEADY or have.shape[0] < want.shape[0] or have.shape[1] < want.shape[1]:
        return None
    if near:
        x0, y0 = max(0, near[0] - 60), max(0, near[1] - 60)
        part = have[y0 : near[1] + 60 + want.shape[0], x0 : near[0] + 60 + want.shape[1]]
        if part.shape[0] >= want.shape[0] and part.shape[1] >= want.shape[1]:
            s = scores(part, want)
            y, x = np.unravel_index(int(s.argmax()), s.shape)
            if s[y, x] >= SURE_HERE:
                return int(x) + x0, int(y) + y0
    s = scores(have, want)
    y, x = np.unravel_index(int(s.argmax()), s.shape)
    if s[y, x] < SURE_ANYWHERE:
        return None
    s[max(0, y - 6) : y + 7, max(0, x - 6) : x + 7] = 0
    return None if s.max() > 0.97 else (int(x), int(y))  # two places look the same: better ask than press the wrong one
