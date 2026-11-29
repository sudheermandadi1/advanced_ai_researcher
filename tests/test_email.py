
from pathlib import Path
from types import SimpleNamespace
from email import policy
from email.parser import BytesParser

import pytest

import backend.email_agent as email_agent
from backend.email_tool import generate_pdf


def test_email_context_validation():

    valid_context = SimpleNamespace(
        context={
            "authorized_email": "test@example.com",
            "report_data": {
                "short_summary": "Research summary",
                "markdown_report": "# Research report",
            },
        }
    )

    recipient, report = email_agent.get_email_context(
        valid_context
    )

    assert recipient == "test@example.com"
    assert report["short_summary"] == "Research summary"

    missing_recipient = SimpleNamespace(
        context={
            "authorized_email": "",
            "report_data": {
                "short_summary": "Summary",
                "markdown_report": "# Report",
            },
        }
    )

    with pytest.raises(ValueError):
        email_agent.get_email_context(missing_recipient)

    missing_report = SimpleNamespace(
        context={
            "authorized_email": "test@example.com",
            "report_data": None,
        }
    )

    with pytest.raises(ValueError):
        email_agent.get_email_context(missing_report)


def test_pdf_generation_and_ses_attachment(monkeypatch):

    pdf_path = generate_pdf(
        "# AI Research Report\n\n"
        "This is a test research report."
    )

    pdf_file = Path(pdf_path)

    assert pdf_file.exists()
    assert pdf_file.stat().st_size > 0
    assert pdf_file.read_bytes().startswith(b"%PDF")

    ses_calls = []

    def fake_send_email(**kwargs):
        ses_calls.append(kwargs)

        return {
            "MessageId": "test-ses-message-id",
        }

    monkeypatch.setattr(
        email_agent,
        "EMAIL_ADDRESS",
        "sender@example.com",
    )

    monkeypatch.setattr(
        email_agent.ses_client,
        "send_email",
        fake_send_email,
    )

    try:
        message_id = email_agent.send_email(
            recipient_email="test@example.com",
            subject="Research report",
            text_body="Your report is attached.",
            html_body="<p>Your report is attached.</p>",
            pdf_path=pdf_path,
        )

        assert message_id == "test-ses-message-id"
        assert len(ses_calls) == 1

        ses_request = ses_calls[0]

        assert ses_request["FromEmailAddress"] == "sender@example.com"
        assert ses_request["Destination"]["ToAddresses"] == [
            "test@example.com"
        ]

        raw_email = ses_request["Content"]["Raw"]["Data"]

        message = BytesParser(
            policy=policy.default
        ).parsebytes(raw_email)

        assert message["To"] == "test@example.com"
        assert message["Subject"] == "Research report"

        attachments = list(message.iter_attachments())

        assert len(attachments) == 1
        assert attachments[0].get_filename() == "Research_Report.pdf"
        assert attachments[0].get_content_type() == "application/pdf"

    finally:
        pdf_file.unlink(missing_ok=True)
