"""Document intelligence rules (plan §5): pure and deterministic.

- files.py       what may be uploaded (type sniffing, size, names, fingerprint)
- extraction.py  the JSON schema the AI must fill, and the reader interface
- review.py      backend validation of an extraction against the books
- proposal.py    the draft record a reviewed document suggests

The AI only *reads* documents (integrations/claude_reader.py). Everything that
decides what is valid, what matches, and what to propose lives here, so it can
be tested without a model and explained to a person.
"""
