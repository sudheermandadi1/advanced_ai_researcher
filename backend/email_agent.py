
import logging
import os

from email.message import EmailMessage
from email.policy import SMTP
from io import BytesIO
from pathlib import Path

import boto3

from botocore.exceptions import (
    BotoCoreError,
    ClientError,
)

from pypdf import PdfReader

from agents import (
    Agent,
    ModelSettings,
    RunContextWrapper,
    function_tool,
)

from backend.config import settings

from backend.email_tool import (
    generate_pdf,
    validate_pdf,
)


logger = logging.getLogger(__name__)

EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS")

SES_REGION = os.getenv(
    "AWS_REGION",
    "eu-central-1",
)

ses_client = boto3.client(
    "sesv2",
    region_name=SES_REGION,
)

MODEL_NAME = settings.email_model


def get_email_context(ctx: RunContextWrapper[dict]):
    """Retrieve trusted recipient and report information."""

    context = ctx.context

    recipient = context.get("authorized_email")

    if (
        not isinstance(recipient, str)
        or not recipient.strip()
    ):
        raise ValueError(
            "Recipient email address is missing."
        )

    report_data = context.get("report_data")

    if not isinstance(report_data, dict):
        raise ValueError(
            "Trusted research report data is missing."
        )

    markdown_report = report_data.get(
        "markdown_report"
    )

    short_summary = report_data.get(
        "short_summary"
    )

    if (
        not isinstance(markdown_report, str)
        or not markdown_report.strip()
    ):
        raise ValueError(
            "Research report is empty."
        )

    if (
        not isinstance(short_summary, str)
        or not short_summary.strip()
    ):
        raise ValueError(
            "Research summary is empty."
        )

    return recipient.strip(), report_data


@function_tool
def generate_pdf_tool(
    ctx: RunContextWrapper[dict],
) -> str:
    """Generate and validate the PDF using trusted report data."""

    logger.info("PDF generation tool started.")

    try:

        _, report_data = get_email_context(ctx)

        pdf_path = Path(
            generate_pdf(
                report_data["markdown_report"]
            )
        ).resolve()

        page_count = validate_pdf(
            str(pdf_path)
        )

        ctx.context["generated_pdf_path"] = str(
            pdf_path
        )

        logger.info(
            "PDF generated and validated. "
            "Size: %d bytes, Pages: %d",
            pdf_path.stat().st_size,
            page_count,
        )

        return str(pdf_path)

    except Exception:

        logger.exception(
            "PDF generation tool failed."
        )

        raise


def send_email(
    recipient_email: str,
    subject: str,
    text_body: str,
    html_body: str,
    pdf_path: str,
):
    """Construct and send a MIME email through Amazon SES."""

    logger.info(
        "Starting Amazon SES email delivery."
    )

    if not EMAIL_ADDRESS:
        raise RuntimeError(
            "EMAIL_ADDRESS is not configured."
        )

    pdf_file = Path(pdf_path).resolve()

    if not pdf_file.is_file():
        raise FileNotFoundError(
            "Generated PDF file not found."
        )

    if pdf_file.suffix.lower() != ".pdf":
        raise ValueError(
            "Attachment must be a PDF file."
        )

    # Read the original PDF bytes.
    pdf_bytes = pdf_file.read_bytes()

    # Validate the exact bytes that will be attached.
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError(
            "Attachment has an invalid PDF signature."
        )

    if b"%%EOF" not in pdf_bytes[-1024:]:
        raise ValueError(
            "Attachment appears to be incomplete."
        )

    reader = PdfReader(
        BytesIO(pdf_bytes),
        strict=True,
    )

    if reader.is_encrypted:
        raise ValueError(
            "Cannot send an encrypted PDF attachment."
        )

    page_count = len(reader.pages)

    if page_count < 1:
        raise ValueError(
            "PDF attachment contains no pages."
        )

    logger.info(
        "PDF attachment validated. "
        "Size: %d bytes, Pages: %d",
        len(pdf_bytes),
        page_count,
    )

    # Construct email.
    message = EmailMessage(
        policy=SMTP
    )

    message["From"] = EMAIL_ADDRESS
    message["To"] = recipient_email
    message["Subject"] = subject

    message.set_content(
        text_body
    )

    message.add_alternative(
        html_body,
        subtype="html",
    )

    # Attach the actual PDF bytes.
    message.add_attachment(
        pdf_bytes,
        maintype="application",
        subtype="pdf",
        filename="Research_Report.pdf",
    )

    raw_email = message.as_bytes(
        policy=SMTP
    )

    logger.info(
        "MIME email prepared. "
        "Raw email size: %d bytes. "
        "PDF size: %d bytes.",
        len(raw_email),
        len(pdf_bytes),
    )

    try:

        logger.info(
            "Submitting email through SES in region %s.",
            SES_REGION,
        )

        response = ses_client.send_email(
            FromEmailAddress=EMAIL_ADDRESS,
            Destination={
                "ToAddresses": [
                    recipient_email
                ],
            },
            Content={
                "Raw": {
                    "Data": raw_email,
                },
            },
        )

        message_id = response.get(
            "MessageId"
        )

        if not message_id:
            raise RuntimeError(
                "SES did not return an email MessageId."
            )

        logger.info(
            "SES accepted email. Message ID: %s",
            message_id,
        )

        return message_id

    except ClientError as exc:

        error = exc.response.get(
            "Error",
            {},
        )

        logger.error(
            "SES rejected email. Code: %s, Message: %s",
            error.get("Code"),
            error.get("Message"),
        )

        raise

    except BotoCoreError:

        logger.exception(
            "AWS SDK error during SES delivery."
        )

        raise

    except Exception:

        logger.exception(
            "Unexpected error during SES delivery."
        )

        raise


@function_tool
def send_email_tool(
    ctx: RunContextWrapper[dict],
    subject: str,
    text_body: str,
    html_body: str,
    pdf_path: str,
) -> str:
    """Send the report PDF to the application-authorized recipient."""

    logger.info("Email sending tool started.")

    try:

        recipient_email, _ = get_email_context(ctx)

        if (
            not subject
            or not subject.strip()
        ):
            raise ValueError(
                "Email subject cannot be empty."
            )

        if (
            not text_body
            or not text_body.strip()
        ):
            raise ValueError(
                "Email body cannot be empty."
            )

        if (
            not html_body
            or not html_body.strip()
        ):
            raise ValueError(
                "HTML email body cannot be empty."
            )

        generated_pdf_path = ctx.context.get(
            "generated_pdf_path"
        )

        if not generated_pdf_path:
            raise ValueError(
                "PDF must be generated before sending."
            )

        requested_path = Path(
            pdf_path
        ).resolve()

        authorized_path = Path(
            generated_pdf_path
        ).resolve()

        if requested_path != authorized_path:
            raise ValueError(
                "The supplied PDF path does not match "
                "the PDF generated during this run."
            )

        message_id = send_email(
            recipient_email=recipient_email,
            subject=subject.strip(),
            text_body=text_body,
            html_body=html_body,
            pdf_path=str(authorized_path),
        )

        logger.info(
            "Email successfully accepted by SES. "
            "Message ID: %s",
            message_id,
        )

        # Remove temporary file only after SES accepts it.
        try:

            os.remove(authorized_path)

            logger.info(
                "Temporary PDF file removed."
            )

        except OSError:

            logger.warning(
                "Could not remove temporary PDF file.",
                exc_info=True,
            )

        ctx.context.pop(
            "generated_pdf_path",
            None,
        )

        return (
            f"Email successfully submitted to Amazon SES "
            f"for {recipient_email}. "
            f"Research_Report.pdf was attached. "
            f"SES Message ID: {message_id}"
        )

    except Exception:

        # Keep the generated PDF if sending fails.
        logger.exception(
            "Email sending tool failed. "
            "Generated PDF is retained for debugging."
        )

        raise


email_agent = Agent(
    name="Email Agent",

    instructions="""
You are a professional email assistant responsible
for delivering completed research reports.

The application provides trusted workflow context.

The trusted context contains:

- authorized_email
- report_data.short_summary
- report_data.markdown_report

You must never change the recipient or research report.

STRICT TOOL EXECUTION ORDER:

STEP 1: GENERATE PDF

- Call generate_pdf_tool exactly once.
- Do not provide or modify the report content.
- The application retrieves the authoritative report.
- Preserve the exact PDF path returned by the tool.

STEP 2: PREPARE EMAIL

Prepare a professional email.

Create:

- A clear subject.
- A short professional introduction.
- A concise summary of the research.
- A statement that the complete research report is attached.

Prepare both:

- Plain-text email body.
- HTML email body.

Use the original topic and summary supplied in the task input.

STEP 3: SEND EMAIL

Call send_email_tool exactly once.

Supply:

- Subject.
- Plain-text email body.
- HTML email body.
- Exact PDF path returned by generate_pdf_tool.

Do not supply or change the recipient address.
The application determines the recipient.

STEP 4: REPORT RESULT

Return the actual result from send_email_tool.

SECURITY RULES:

- Never invent or change a recipient.
- Never generate a replacement research report.
- Never claim email success without tool confirmation.
- Never call the send tool before PDF generation.
- Never call either tool more than once.
""",

    tools=[
        generate_pdf_tool,
        send_email_tool,
    ],

    model=MODEL_NAME,

    model_settings=ModelSettings(
        tool_choice="auto",
    ),
)
