_CP1252_REVERSE = {}
for _byte in range(256):
    _char = bytes([_byte]).decode("cp1252", errors="ignore")
    if _char:
        _CP1252_REVERSE[_char] = _byte

_MOJIBAKE_MARKERS = ("Ã", "Â", "â", "ð", "Ð", "Ñ", "\ufffd")


def _mojibake_score(text):
    if not isinstance(text, str) or not text:
        return 0
    marker_count = sum(text.count(marker) for marker in _MOJIBAKE_MARKERS)
    control_count = sum(1 for ch in text if 0x80 <= ord(ch) <= 0x9F)
    return marker_count * 2 + control_count * 3


def _decode_cp1252_mojibake(text):
    raw = bytearray()
    for ch in text:
        if ch in _CP1252_REVERSE:
            raw.append(_CP1252_REVERSE[ch])
        elif ord(ch) <= 255:
            raw.append(ord(ch))
        else:
            return None

    try:
        return bytes(raw).decode("utf-8")
    except UnicodeDecodeError:
        return None


def _is_mojibake_unit(ch):
    codepoint = ord(ch)
    return (
        codepoint >= 0x80
        and (ch in _CP1252_REVERSE or codepoint <= 0xFF or ch in _MOJIBAKE_MARKERS)
    )


def _repair_runs(text):
    chunks = []
    current = []

    def flush_run():
        if not current:
            return
        run = "".join(current)
        fixed = _decode_cp1252_mojibake(run)
        if fixed and _mojibake_score(fixed) < _mojibake_score(run):
            chunks.append(fixed)
        else:
            chunks.append(run)
        current.clear()

    for ch in text:
        if _is_mojibake_unit(ch):
            current.append(ch)
        else:
            flush_run()
            chunks.append(ch)
    flush_run()
    return "".join(chunks)


def repair_mojibake(value):
    if not isinstance(value, str) or not value:
        return value

    repaired = value
    for _ in range(2):
        full = _decode_cp1252_mojibake(repaired)
        if full and full != repaired and _mojibake_score(full) < _mojibake_score(repaired):
            repaired = full
            continue

        partial = _repair_runs(repaired)
        if partial != repaired and _mojibake_score(partial) < _mojibake_score(repaired):
            repaired = partial
            continue
        break

    return repaired


def repair_mojibake_in_obj(value):
    if isinstance(value, str):
        return repair_mojibake(value)
    if isinstance(value, list):
        return [repair_mojibake_in_obj(item) for item in value]
    if isinstance(value, dict):
        return {key: repair_mojibake_in_obj(item) for key, item in value.items()}
    return value
