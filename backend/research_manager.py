
import json

from agents import Agent, Runner, RunContextWrapper, function_tool

from backend.config import settings
from backend.schemas import (
    PlannerDecision,
    ReportData,
    SearchResult,
    WebSearchItem,
    WorkflowResult,
)

from backend.planner_agent import planner_agent
from backend.search_agent import search_agent
from backend.writer_agent import writer_agent
from backend.email_agent import email_agent


async def extract_planner_output(result):
    if result.final_output is None:
        raise ValueError("Planner returned no output.")

    return result.final_output.model_dump_json()


async def run_planner_tool(input_text: str, context: dict):
    result = await Runner.run(
        planner_agent,
        input_text,
        context=context,
    )

    if result.final_output is None:
        raise ValueError("Planner returned no output.")

    return result.final_output


@function_tool
async def execute_approved_search(
    ctx: RunContextWrapper[dict],
    search_id: int,
    query: str,
    reason: str,
) -> str:
    """
    Execute a search only if its ID and query were approved
    by the user and validated by the backend.
    """

    approved = ctx.context.get("approved_searches", [])

    approved_by_id = {
        item["id"]: item
        for item in approved
    }

    if search_id not in approved_by_id:
        raise PermissionError(
            f"Search {search_id} was not approved."
        )

    authorized = approved_by_id[search_id]

    if query != authorized["query"]:
        raise PermissionError(
            "Search query does not match the approved query."
        )

    completed_ids = ctx.context.setdefault(
        "completed_search_ids",
        [],
    )

    if search_id in completed_ids:
        raise PermissionError(
            f"Search {search_id} has already been executed."
        )

    search_input = json.dumps({
        "search_id": search_id,
        "query": authorized["query"],
        "reason": authorized["reason"],
    })

    result = await Runner.run(
        search_agent,
        search_input,
        context=ctx.context,
    )

    if result.final_output is None:
        raise ValueError(
            f"Search Agent failed for search {search_id}."
        )

    search_result = result.final_output

    if not isinstance(search_result, SearchResult):
        search_result = SearchResult.model_validate(
            search_result
        )  

    if search_result.search_id != search_id:
        raise ValueError(
            "Search Agent returned an unexpected search ID."
        )

    if search_result.query != authorized["query"]:
        raise ValueError(
            "Search Agent returned an unexpected query."
        )

    ctx.context.setdefault(
        "search_results",
        [],
    ).append(search_result.model_dump())

    completed_ids.append(search_id)

    return search_result.model_dump_json()


@function_tool
async def write_research_report(
    ctx: RunContextWrapper[dict],
) -> str:
    """
    Write a report using all approved search results.
    """

    approved = ctx.context.get("approved_searches", [])
    results = ctx.context.get("search_results", [])

    approved_ids = {
        item["id"]
        for item in approved
    }

    completed_ids = {
        item["search_id"]
        for item in results
    }

    if approved_ids != completed_ids:
        raise PermissionError(
            "Not all approved searches have been completed."
        )

    writer_input = json.dumps({
        "original_topic": ctx.context["original_topic"],
        "search_results": results,
    })

    result = await Runner.run(
        writer_agent,
        writer_input,
        context=ctx.context,
    )

    if result.final_output is None:
        raise ValueError("Writer Agent returned no report.")

    report = result.final_output

    if not isinstance(report, ReportData):
        report = ReportData.model_validate(report)

    ctx.context["report_data"] = report.model_dump()

    return report.model_dump_json()


@function_tool
def request_email_input(
    ctx: RunContextWrapper[dict],
) -> str:
    """
    Tell the application that the report is ready
    and the frontend must collect an email address.
    """

    ctx.context["email_input_required"] = True

    return "EMAIL_INPUT_REQUIRED"


@function_tool
async def deliver_research_report(
    ctx: RunContextWrapper[dict],
    recipient_email: str,
) -> str:
    """
    Deliver the completed report using the Email Agent.
    """

    if ctx.context.get("email_authorized") is not True:
        raise PermissionError(
            "Email sending has not been authorized."
        )

    authorized_email = ctx.context.get("authorized_email")

    if (
        not authorized_email
        or recipient_email.strip().casefold()
        != authorized_email.strip().casefold()
    ):
        raise PermissionError(
            "Recipient does not match the authorized address."
        )

    report = ctx.context.get("report_data")

    if not report:
        raise ValueError("No completed report is available.")

    email_input = json.dumps({
        "original_topic": ctx.context["original_topic"],
        "short_summary": report["short_summary"],
        "markdown_report": report["markdown_report"],
        "recipient_email": authorized_email,
    })

    result = await Runner.run(
        email_agent,
        email_input,
        context=ctx.context,
    )

    return str(result.final_output)


research_manager = Agent(
    name="Research Manager",

    model=settings.email_model,

    instructions="""
You are the central Research Manager.

You orchestrate the research workflow by calling specialist
agents through the tools provided to you.

The application provides trusted workflow context.

You must follow the action specified in that context.

==================================================
INITIAL RESEARCH AND CLARIFICATION
==================================================

For action initial or clarification:

1. Call the Planner Agent using the supplied research topic
   and workflow context.
2. Interpret the structured PlannerDecision.
3. If status is needs_clarification:
   return WorkflowResult with needs_clarification.
4. If status is awaiting_selection:
   return WorkflowResult with awaiting_selection.
5. Do not execute searches during these stages.

==================================================
APPROVED SEARCH EXECUTION
==================================================

For action selection:

1. Read approved_searches from trusted application context.
2. Call execute_approved_search for every approved search.
3. Do not change search IDs.
4. Do not change queries.
5. Do not add searches.
6. Do not skip approved searches.
7. Never attempt to execute a search not in approved_searches.
8. After all approved searches finish, call
   write_research_report.

Then call request_email_input.

Return WorkflowResult with:
- status awaiting_email
- short_summary
- markdown_report
- follow_up_questions
- email_status not_requested

==================================================
EMAIL DELIVERY
==================================================

For action email:

1. Check that the context says email_authorized is true.
2. Call deliver_research_report exactly once.
3. Use the authorized recipient supplied in context.
4. Do not conduct new research.
5. Do not rewrite the report.

Return WorkflowResult with:
- status completed
- email_status sent
- message containing the actual delivery result

==================================================
IMPORTANT
==================================================

- Do not invent search approvals.
- Do not bypass the approved-search tool.
- Do not claim a search was completed unless its tool succeeded.
- Do not claim an email was sent unless the email tool succeeded.
- Return only WorkflowResult.
""",

    tools=[
        planner_agent.as_tool(
            tool_name="plan_research",
            tool_description="Plan research and determine whether clarification or search proposals are required.",
            custom_output_extractor=extract_planner_output,
        ),
        execute_approved_search,
        write_research_report,
        request_email_input,
        deliver_research_report,
    ],

    output_type=WorkflowResult,
)
