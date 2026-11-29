
import logging
import os
import re
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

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
    value = escape(text)

    value = re.sub(
        r"\[([^\]]+)\]\((https?://[^)]+)\)",
        r'<link href="\2" color="blue">\1</link>',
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

    def flush_paragraph():
        nonlocal paragraph_lines

        if paragraph_lines:
            value = " ".join(x.strip() for x in paragraph_lines)

            story.append(
                Paragraph(
                    inline_markdown(value),
                    styles["BodyCustom"],
                )
            )
            story.append(Spacer(1, 4))
            paragraph_lines = []

    def flush_list():
        nonlocal list_items

        if list_items:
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
                    bulletType="bullet",
                    leftIndent=16,
                )
            )
            story.append(Spacer(1, 5))
            list_items = []

    logger.info("Converting Markdown report into PDF elements.")

    for line in markdown.replace("\r\n", "\n").split("\n"):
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

        if not line.strip():
            flush_paragraph()
            flush_list()
            continue

        heading = re.match(r"^(#{1,4})\s+(.+)$", line)

        if heading:
            flush_paragraph()
            flush_list()

            story.append(
                Paragraph(
                    inline_markdown(heading.group(2)),
                    styles[f"H{len(heading.group(1))}"],
                )
            )
            continue

        bullet = re.match(r"^\s*[-*+]\s+(.+)$", line)
        numbered = re.match(r"^\s*\d+[.)]\s+(.+)$", line)

        if bullet or numbered:
            flush_paragraph()
            list_items.append((bullet or numbered).group(1))
            continue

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


def generate_pdf(markdown_report: str) -> str:
    logger.info("Starting PDF generation.")

    if not markdown_report or not markdown_report.strip():
        raise ValueError("Cannot generate PDF from an empty report.")

    styles = getSampleStyleSheet()

    styles.add(ParagraphStyle(
        name="BodyCustom",
        parent=styles["BodyText"],
        fontSize=9,
        leading=13,
    ))

    styles.add(ParagraphStyle(
        name="H1",
        parent=styles["Heading1"],
        fontSize=16,
        leading=20,
        spaceBefore=14,
        spaceAfter=8,
    ))

    styles.add(ParagraphStyle(
        name="H2",
        parent=styles["Heading2"],
        fontSize=13,
        leading=17,
        spaceBefore=10,
        spaceAfter=6,
    ))

    styles.add(ParagraphStyle(
        name="H3",
        parent=styles["Heading3"],
        fontSize=11,
        leading=14,
        spaceBefore=8,
        spaceAfter=4,
    ))

    styles.add(ParagraphStyle(
        name="H4",
        parent=styles["Heading3"],
        fontSize=10,
        leading=13,
        spaceBefore=6,
        spaceAfter=3,
    ))

    styles.add(ParagraphStyle(
        name="CodeCustom",
        parent=styles["Code"],
        fontSize=7,
        leading=9,
        backColor=colors.whitesmoke,
    ))

    fd, filename = tempfile.mkstemp(
        prefix="research-report-",
        suffix=".pdf",
    )
    os.close(fd)

    try:
        logger.info("Created temporary PDF file.")

        document = SimpleDocTemplate(
            filename,
            pagesize=A4,
            rightMargin=18 * mm,
            leftMargin=18 * mm,
            topMargin=18 * mm,
            bottomMargin=18 * mm,
        )

        story = markdown_to_story(markdown_report, styles)

        logger.info("Building PDF document.")

        document.build(story)

        pdf_path = Path(filename)

        if not pdf_path.exists() or pdf_path.stat().st_size == 0:
            raise RuntimeError("Generated PDF is missing or empty.")

        logger.info(
            "PDF generation successful. Size: %d bytes.",
            pdf_path.stat().st_size,
        )

        return filename

    except Exception:
        logger.exception("PDF generation failed.")
        Path(filename).unlink(missing_ok=True)
        raise
