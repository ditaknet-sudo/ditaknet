from ditaknet.notifications.telegram import TelegramNotifier


def test_format_message_escapes_html_and_preserves_block_structure() -> None:
    subject = "Disk space alarm"
    message = "Host <prod-01> has 90% used\nValue: 90%"

    formatted = TelegramNotifier._format_message(subject, message, severity="critical")

    assert "<b>🚨 Disk space alarm</b>" in formatted
    assert "&lt;prod-01&gt;" in formatted
    assert "<pre>" in formatted
    assert "90%" in formatted
