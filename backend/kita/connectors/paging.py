"""Where the next read of a cursor-paged list starts.

PayMongo and Xendit page with "the id after this one" but don't document which way their lists
run. If the newest comes first, carrying on from the last id would never reach a new payment. So
the direction is taken from the dates: an oldest-first list carries on where it ended, any other
is read again from the top, down to a little before the newest item already read.
"""

from typing import Any

DAY = 86_400


def advance(
    state: dict[str, Any], seen: list[tuple[str, int]], more: bool, overlap: int
) -> tuple[dict[str, Any], bool]:
    """Move on by one page of (id, created timestamp). Returns the new state and whether the
    read is finished; a finished state is where the next read starts."""
    s = dict(state)
    if seen:
        stamps = [t for _, t in seen]
        s.setdefault("first", stamps[0])
        s["last"], s["after"] = stamps[-1], seen[-1][0]
        s["newest"] = max(s.get("newest", 0), *stamps)
        if s["first"] > s["last"] and s["last"] < s.get("until", 0):
            more = False  # newest first, and back at what the previous read covered
    if more and seen:
        return s, False
    if s.get("rising") or ("first" in s and s["first"] < s["last"]):
        return {"rising": True, "after": s.get("after")}, True
    if "newest" in s:
        return {"until": max(s["newest"] - overlap, s.get("until", 0))}, True
    return {"until": s["until"]} if "until" in s else {}, True
