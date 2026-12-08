"""Identifiers are detected without storing raw matches in feature metadata."""

from app.core.privacy import inspect


def test_optional_redaction_and_card_validation():
    text = "Email me at person@example.org and charge 4111 1111 1111 1111."
    unchanged, metadata = inspect(text, False)
    assert unchanged == text
    assert metadata == {
        "detected": True,
        "types": ["email", "payment_card"],
        "redacted": False,
    }
    redacted, metadata = inspect(text, True)
    assert "person@example.org" not in redacted
    assert "4111 1111 1111 1111" not in redacted
    assert metadata["redacted"] is True
    assert inspect("4111 1111 1111 1112", False)[1]["detected"] is False
