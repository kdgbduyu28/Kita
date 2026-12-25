"""New payments are found whichever way a provider's list runs."""

import pytest

from kita.connectors.paging import advance


def read(items: list[tuple[str, int]], state: dict[str, object], size: int = 2) -> tuple[list[str], dict[str, object]]:
    """One whole read of a list that pages with "the id after this one"."""
    got: list[str] = []
    done = False
    while not done:
        ids = [i for i, _ in items]
        start = ids.index(state["after"]) + 1 if state.get("after") else 0
        page = items[start:start + size]
        got += [i for i, _ in page]
        state, done = advance(state, page, start + size < len(items), overlap=10)
    return got, state


@pytest.mark.parametrize("newest_first", [True, False])
def test_new_items_are_found(newest_first: bool) -> None:
    items = [(f"p{n}", n * 100) for n in range(1, 8)]

    def listed(count: int) -> list[tuple[str, int]]:
        return items[:count][::-1] if newest_first else items[:count]

    got, state = read(listed(5), {})
    assert len(got) == 5
    got, state = read(listed(7), state)
    assert {"p6", "p7"} <= set(got)
    assert "p1" not in got  # but not the whole history again
    got, _ = read(listed(7), state)
    assert "p1" not in got


def test_a_list_that_starts_empty_or_with_one_item() -> None:
    got, state = read([], {})
    assert got == [] and state == {}
    got, state = read([("p1", 100)], state)
    assert got == ["p1"]
    got, state = read([("p2", 200), ("p1", 100)], state)
    assert "p2" in got
    # Nothing new keeps the place.
    assert read([], state)[1] == state
