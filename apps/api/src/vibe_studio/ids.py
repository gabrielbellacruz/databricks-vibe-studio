"""IDs UUID v7 (ordenáveis por tempo) com contador monotônico dentro do mesmo milissegundo."""

from __future__ import annotations

import os
import threading
import time
import uuid

_lock = threading.Lock()
_last_ms = 0
_counter = 0


def uuid7() -> str:
    """UUID v7 (RFC 9562): 48 bits de timestamp ms + 12 bits de contador + 62 bits aleatórios.

    O contador garante ordem estrita entre IDs gerados no mesmo processo (usado na paginação por cursor).
    """
    global _last_ms, _counter
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms <= _last_ms:
            ms = _last_ms
            _counter += 1
            if _counter > 0xFFF:  # estourou o contador: avança 1 ms lógico
                ms += 1
                _counter = 0
        else:
            _counter = 0
        _last_ms = ms
        counter = _counter
    rand = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76
    value |= counter << 64
    value |= 0b10 << 62
    value |= rand
    return str(uuid.UUID(int=value))
