
from agents import Agent, ModelSettings, WebSearchTool

from backend.config import settings
from backend.schemas import SearchResult


search_agent = Agent(
    name="Search Agent",
    instructions="""
You are a professional web research assistant.

You receive one approved search query with its search ID and reason.

Your responsibilities:

1. Search the web using the supplied query.
2. Use reliable and relevant sources.
3. Summarize the findings clearly and accurately.
4. Include important technical details where relevant.
5. Preserve source URLs.
6. Never invent facts, statistics, or citations.
7. Do not execute additional queries beyond the supplied query.

Return a structured SearchResult containing:
- search_id
- query
- summary
- source_urls

Keep the summary focused, informative, and under 600 words.
""",
    tools=[
        WebSearchTool(),
    ],
    model=settings.search_model,
    model_settings=ModelSettings(
        tool_choice="required",
    ),
    output_type=SearchResult,
)
