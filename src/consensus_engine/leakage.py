"""Knowledge-cutoff leakage rule.

A model whose training data extends past a question's resolution date may simply remember
the answer. Such (model, question) pairs are contaminated and must be excluded or flagged.
"""

from __future__ import annotations

from datetime import date


def is_contaminated(resolves_at: date, knowledge_cutoff: date) -> bool:
    """True if the question resolved before the model's knowledge cutoff."""
    return resolves_at < knowledge_cutoff
