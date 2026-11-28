import hashlib
import re


def normalize_header(h: str) -> str:
    return re.sub(r"\s+", " ", h.replace("﻿", "")).strip().lower()


def fingerprint(headers: list[str]) -> str:
    """Order-sensitive hash of a file's normalized headers, identifying its layout."""
    return hashlib.sha256("|".join(normalize_header(h) for h in headers).encode()).hexdigest()
