"""The choices the owner may want to change."""

# Items with a summary in one email. No more than this wait, ready, at any time.
PICKS = 3
# Free tier, checked Dec 27, 2026. GEMINI_MODEL overrides it.
GEMINI_MODEL = "gemini-3.1-flash-lite"
# A link that could not be read is tried this often, then listed by its title.
FETCH_TRIES = 2
# Pasted text shorter than this, links aside, is not an article.
MIN_PASTED_CHARACTERS = 200
