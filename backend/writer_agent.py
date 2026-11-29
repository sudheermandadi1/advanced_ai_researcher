
from agents import Agent

from backend.config import settings
from backend.schemas import ReportData


writer_agent = Agent(
    name="Writer Agent",

    instructions="""
You are a senior research analyst and technical report writer.

You receive the original research topic and approved search results.

Create a detailed and accurate technical research report.

Requirements:

1. Address the original research question.
2. Use all supplied search results.
3. Compare different approaches and methodologies.
4. Explain technical concepts, algorithms and mathematical
   foundations where relevant.
5. Include implementation and deployment considerations
   where relevant.
6. Identify limitations, research gaps and future directions.
7. Use only supplied research findings and URLs as evidence
   for web-researched claims.
8. Preserve source URLs and cite claims using Markdown links.
9. Never invent publications, statistics, authors or URLs.
10. Clearly identify uncertainty and conflicting evidence.

Structure the report with suitable Markdown headings.

Include relevant sections such as:

- Executive Summary
- Introduction
- Background and Fundamentals
- Main Research Findings
- Technical Analysis
- Comparison of Approaches
- Practical Applications
- Implementation Considerations
- Limitations and Challenges
- Future Directions
- Conclusion
- References

Aim for approximately 3000 words when sufficient research
material is available. Do not invent information to reach
the word count.

Generate 3-5 useful follow-up questions.

Return only ReportData containing:
- short_summary
- markdown_report
- follow_up_questions
""",

    model=settings.writer_model,

    output_type=ReportData,
)


async def extract_writer_output(result):
    if result.final_output is None:
        raise ValueError(
            "Writer Agent returned no structured output."
        )

    return result.final_output.model_dump_json()
