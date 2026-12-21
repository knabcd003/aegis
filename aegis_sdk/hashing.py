"""Deterministic fingerprints for values crossing edges (used by gates and, later, traces)."""
from __future__ import annotations

import hashlib
import math
from typing import Any

import numpy as np
import pandas as pd


def _feed(h: "hashlib._Hash", value: Any) -> None:
    if isinstance(value, pd.DataFrame):
        h.update(b"DF")
        h.update(repr(list(value.columns)).encode())
        h.update(repr(list(map(str, value.dtypes))).encode())
        h.update(pd.util.hash_pandas_object(value, index=True).to_numpy().tobytes())
    elif isinstance(value, pd.Series):
        h.update(b"S")
        h.update(repr((value.name, str(value.dtype))).encode())
        h.update(pd.util.hash_pandas_object(value, index=True).to_numpy().tobytes())
    elif isinstance(value, pd.Index):
        h.update(b"I")
        h.update(pd.util.hash_pandas_object(value).to_numpy().tobytes())
    elif isinstance(value, np.ndarray):
        h.update(b"A")
        h.update(repr((value.dtype.str, value.shape)).encode())
        h.update(np.ascontiguousarray(value).tobytes())
    elif isinstance(value, dict):
        h.update(b"D")
        for k in sorted(value, key=repr):
            _feed(h, k)
            _feed(h, value[k])
    elif isinstance(value, (list, tuple)):
        h.update(b"L")
        for v in value:
            _feed(h, v)
    elif isinstance(value, float) and math.isnan(value):
        h.update(b"F:nan")
    else:
        h.update(f"{type(value).__name__}:{value!r}".encode())


def fingerprint(value: Any) -> str:
    """16-hex-char content hash. Equal values (NaN == NaN) give equal fingerprints."""
    h = hashlib.sha256()
    _feed(h, value)
    return h.hexdigest()[:16]
