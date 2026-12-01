
import logging
import os
import re
import tempfile
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from pypdf import PdfReader

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    ListFlowable,
    ListItem,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
)

logger = logging.getLogger(__name__)


def inline_markdown(text: str) -> str:
    """Convert supported inline Markdown into ReportLab markup."""

    value = escape(text)

    value = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        lambda match: (
            f'<link href="{match.group(2)}" color="blue">'
            f'{match.group(1)}</link>'
        ),
        value,
    )

    value = re.sub(
        r"\*\*(.+?)\*\*",
        r"<b>\1</b>",
        value,
    )

    value = re.sub(
        r"(?<!\*)\*([^*]+)\*(?!\*)",
        r"<i>\1</i>",
        value,
    )

    value = re.sub(
        r"`([^`]+)`",
        r"<font name='Courier'>\1</font>",
        value,
    )

    return value


def markdown_to_story(markdown: str, styles):
    story = []

    paragraph_lines = []
    list_items = []
    code_lines = []

    in_code = False
    list_type = None

    def flush_paragraph():
        nonlocal paragraph_lines

        if not paragraph_lines:
            return

        value = " ".join(
            line.strip()
            for line in paragraph_lines
        )

        story.append(
            Paragraph(
                inline_markdown(value),
                styles["BodyCustom"],
            )
        )

        story.append(Spacer(1, 4))
        paragraph_lines = []

    def flush_list():
        nonlocal list_items, list_type

        if not list_items:
            return

        items = [
            ListItem(
                Paragraph(
                    inline_markdown(item),
                    styles["BodyCustom"],
                )
            )
            for item in list_items
        ]

        story.append(
            ListFlowable(
                items,
                bulletType=(
                    "1" if list_type == "numbered"
                    else "bullet"
                ),
                leftIndent=18,
            )
        )

        story.append(Spacer(1, 5))

        list_items = []
        list_type = None

    logger.info(
        "Converting Markdown into PDF elements."
    )

    lines = markdown.replace(
        "\r\n",
        "\n",
    ).replace(
        "\r",
        "\n",
    ).split("\n")

    for line in lines:

        # Code block boundaries
        if line.strip().startswith("```"):

            flush_paragraph()
            flush_list()

            if in_code:

                story.append(
                    Preformatted(
                        "\n".join(code_lines),
                        styles["CodeCustom"],
                    )
                )

                story.append(Spacer(1, 6))

                code_lines = []
                in_code = False

            else:
                in_code = True

            continue

        if in_code:
            code_lines.append(line)
            continue

        # Empty lines
        if not line.strip():

            flush_paragraph()
            flush_list()

            continue

        # Headings
        heading = re.match(
            r"^(#{1,4})\s+(.+)$",
            line,
        )

        if heading:

            flush_paragraph()
            flush_list()

            level = len(heading.group(1))

            story.append(
                Paragraph(
                    inline_markdown(heading.group(2)),
                    styles[f"H{level}"],
                )
            )

            continue

        # Horizontal rules
        if line.strip() in {"---", "***", "___"}:

            flush_paragraph()
            flush_list()

            story.extend([
                HRFlowable(
                    width="100%",
                    thickness=0.6,
                    color=colors.grey,
                ),
                Spacer(1, 8),
            ])

            continue

        # Bulleted lists
        bullet = re.match(
            r"^\s*[-*+]\s+(.+)$",
            line,
        )

        # Numbered lists
        numbered = re.match(
            r"^\s*\d+[.)]\s+(.+)$",
            line,
        )

        if bullet or numbered:

            flush_paragraph()

            current_type = (
                "numbered" if numbered
                else "bullet"
            )

            if list_items and list_type != current_type:
                flush_list()

            list_type = current_type

            list_items.append(
                (bullet or numbered).group(1)
            )

            continue

        flush_list()
        paragraph_lines.append(line)

    flush_paragraph()
    flush_list()

    if in_code and code_lines:

        story.append(
            Preformatted(
                "\n".join(code_lines),
                styles["CodeCustom"],
            )
        )

    logger.info(
        "Markdown conversion completed. PDF elements: %d",
        len(story),
    )

    return story


def validate_pdf(pdf_path: str) -> int:
    """Validate the generated PDF and return its page count."""

    path = Path(pdf_path)

    if not path.is_file():
        raise FileNotFoundError(
            "Generated PDF file does not exist."
        )

    if path.stat().st_size == 0:
        raise ValueError(
            "Generated PDF is empty."
        )

    pdf_bytes = path.read_bytes()

    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError(
            "Invalid PDF file signature."
        )

    if b"%%EOF" not in pdf_bytes[-1024:]:
        raise ValueError(
            "PDF end marker is missing. "
            "The PDF may be incomplete."
        )

    reader = PdfReader(
        BytesIO(pdf_bytes),
        strict=True,
    )

    if reader.is_encrypted:
        raise ValueError(
            "Generated PDF is encrypted."
        )

    page_count = len(reader.pages)

    if page_count == 0:
        raise ValueError(
            "Generated PDF contains no pages."
        )

    logger.info(
        "PDF validation successful. Pages: %d, Size: %d bytes.",
        page_count,
        len(pdf_bytes),
    )

    return page_count


def generate_pdf(markdown_report: str) -> str:
    """Generate a PDF from Markdown and return its temporary file path."""

    logger.info("Starting PDF generation.")

    if (
        not isinstance(markdown_report, str)
        or not markdown_report.strip()
    ):
        raise ValueError(
            "Cannot generate PDF from an empty report."
        )

    styles = getSampleStyleSheet()

    styles.add(
        ParagraphStyle(
            name="BodyCustom",
            parent=styles["BodyText"],
            fontSize=9,
            leading=13,
            spaceAfter=3,
        )
    )

    styles.add(
        ParagraphStyle(
            name="H1",
            parent=styles["Heading1"],
            fontSize=16,
            leading=20,
            spaceBefore=14,
            spaceAfter=8,
        )
    )

    styles.add(
        ParagraphStyle(
            name="H2",
            parent=styles["Heading2"],
            fontSize=13,
            leading=17,
            spaceBefore=10,
            spaceAfter=6,
        )
    )

    styles.add(
        ParagraphStyle(
            name="H3",
            parent=styles["Heading3"],
            fontSize=11,
            leading=14,
            spaceBefore=8,
            spaceAfter=4,
        )
    )

    styles.add(
        ParagraphStyle(
            name="H4",
            parent=styles["Heading3"],
            fontSize=10,
            leading=13,
            spaceBefore=6,
            spaceAfter=3,
        )
    )

    styles.add(
        ParagraphStyle(
            name="CodeCustom",
            parent=styles["Code"],
            fontName="Courier",
            fontSize=7,
            leading=9,
            backColor=colors.whitesmoke,
        )
    )

    fd, filename = tempfile.mkstemp(
        prefix="research-report-",
        suffix=".pdf",
    )

    os.close(fd)

    try:

        document = SimpleDocTemplate(
            filename,
            pagesize=A4,
            rightMargin=18 * mm,
            leftMargin=18 * mm,
            topMargin=18 * mm,
            bottomMargin=18 * mm,
            title="Research Report",
            author="AI Research Assistant",
        )

        story = markdown_to_story(
            markdown_report,
            styles,
        )

        logger.info("Building PDF document.")

        document.build(story)

        page_count = validate_pdf(filename)

        logger.info(
            "PDF generation successful. "
            "Pages: %d, Path: %s",
            page_count,
            filename,
        )

        return filename

    except Exception:

        logger.exception(
            "PDF generation or validation failed."
        )

        Path(filename).unlink(
            missing_ok=True
        )

        raise
