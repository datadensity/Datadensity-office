"""The finance copilot (plan §6): pure and deterministic rules.

- understanding.py  the JSON an instruction is turned into (intent + entities)
- drafts.py         backend validation: resolve contacts, calculate, propose a record
- queries.py        controlled, read-only questions over the books

The model only *understands* (integrations/claude_copilot.py) and, for
questions, phrases an answer from results computed here. It never writes:
a draft becomes a record only when a person confirms it through the normal
finance API (decisions.md D-026).
"""
