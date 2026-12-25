"""Text Kita didn't write (report cells, listing titles, PDFs) inside a prompt."""

import re


def fence(tag: str, text: str) -> str:
    """Wrap text in a tag that the text itself can't close or reopen."""
    inside = re.sub(rf"<(?=\s*/?\s*{re.escape(tag)}\b)", "(", text, flags=re.IGNORECASE)
    return f"<{tag}>\n{inside}\n</{tag}>"
