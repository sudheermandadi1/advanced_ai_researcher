import json

from agents import Agent, Runner, RunContextWrapper, function_tool

from backend.config import settings
from backend.database import (
    get_completed_execution_step,
    save_execution_step,
)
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
    Execute an approved search or reuse its saved checkpoint.
    """

    approved = ctx.context.get("approved_searches", [])

    approved_by_id = {
        int(item["id"]): item
        for item in approved
    }

    search_id = int(search_id)

    if search_id not in approved_by_id:
        raise PermissionError(
            f"Search {search_id} was not approved."
        )

    authorized = approved_by_id[search_id]

    if query != authorized["query"]:
        raise PermissionError(
            "Search query does not match the approved query."
        )

    job_id = ctx.context["_job_id"]
    worker_id = ctx.context["_worker_id"]
    fencing_token = ctx.context["_fencing_token"]

    # --------------------------------------------------
    # 1. Check whether this result is already in memory
    # --------------------------------------------------

    results = ctx.context.setdefault(
        "search_results",
        [],
    )

    existing_result = next(
        (
            item for item in results
            if int(item["search_id"]) == search_id
        ),
        None,
    )

    if existing_result is not None:
        return SearchResult.model_validate(
            existing_result
        ).model_dump_json()

    # --------------------------------------------------
    # 2. Check the database checkpoint
    # --------------------------------------------------

    checkpoint = await get_completed_execution_step(
        job_id=job_id,
        step_type="search",
        step_key=str(search_id),
    )

    if checkpoint is not None:

        search_result = SearchResult.model_validate(
            checkpoint
        )

        if search_result.search_id != search_id:
            raise ValueError(
                "Saved checkpoint has an unexpected search ID."
            )

        if search_result.query != authorized["query"]:
            raise ValueError(
                "Saved checkpoint query does not match approval."
            )

        results.append(search_result.model_dump())

        completed_ids = ctx.context.setdefault(
            "completed_search_ids",
            [],
        )

        if search_id not in completed_ids:
            completed_ids.append(search_id)

        return search_result.model_dump_json()

    # --------------------------------------------------
    # 3. No checkpoint exists: execute Search Agent
    # --------------------------------------------------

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

    # --------------------------------------------------
    # 4. Save the result immediately
    # --------------------------------------------------

    saved_result = await save_execution_step(
        job_id=job_id,
        worker_id=worker_id,
        fencing_token=fencing_token,
        step_type="search",
        step_key=str(search_id),
        input_data={
            "search_id": search_id,
            "query": authorized["query"],
            "reason": authorized["reason"],
        },
        output_data=search_result.model_dump(),
    )

    # save_execution_step returns the saved output dictionary.
    # Validate that returned value rather than assuming our
    # newly generated result was the one persisted.
    search_result = SearchResult.model_validate(
        saved_result
    )

    results.append(search_result.model_dump())

    completed_ids = ctx.context.setdefault(
        "completed_search_ids",
        [],
    )

    if search_id not in completed_ids:
        completed_ids.append(search_id)

    return search_result.model_dump_json()



@function_tool
async def write_research_report(
    ctx: RunContextWrapper[dict],
) -> str:
    """
    Reuse a completed report or generate and checkpoint a new one.
    """

    approved = ctx.context.get("approved_searches", [])
    results = ctx.context.get("search_results", [])

    approved_ids = {
        int(item["id"])
        for item in approved
    }

    completed_ids = {
        int(item["search_id"])
        for item in results
    }

    if approved_ids != completed_ids:
        raise PermissionError(
            "Not all approved searches have been completed."
        )

    job_id = ctx.context["_job_id"]
    worker_id = ctx.context["_worker_id"]
    fencing_token = ctx.context["_fencing_token"]

    report_input = {
        "original_topic": ctx.context["original_topic"],
        "approved_search_ids": sorted(approved_ids),
    }

    # --------------------------------------------------
    # 1. Check for an existing report checkpoint
    # --------------------------------------------------

    checkpoint = await get_completed_execution_step(
        job_id=job_id,
        step_type="report",
        step_key="final",
    )

    if checkpoint is not None:

        report = ReportData.model_validate(checkpoint)

        if (
            not report.short_summary.strip()
            or not report.markdown_report.strip()
        ):
            raise ValueError(
                "Saved report checkpoint is incomplete."
            )

        ctx.context["report_data"] = report.model_dump()

        return report.model_dump_json()

    # --------------------------------------------------
    # 2. Generate report only when checkpoint is missing
    # --------------------------------------------------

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
        raise ValueError(
            "Writer Agent returned no report."
        )

    report = result.final_output

    if not isinstance(report, ReportData):
        report = ReportData.model_validate(report)

    if (
        not report.short_summary.strip()
        or not report.markdown_report.strip()
    ):
        raise ValueError(
            "Writer Agent generated an incomplete report."
        )

    # --------------------------------------------------
    # 3. Persist report immediately
    # --------------------------------------------------

    saved_report = await save_execution_step(
        job_id=job_id,
        worker_id=worker_id,
        fencing_token=fencing_token,
        step_type="report",
        step_key="final",
        input_data=report_input,
        output_data=report.model_dump(),
    )

    report = ReportData.model_validate(saved_report)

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

1. Read approved_searches from the trusted application context.

2. Read completed_search_ids and search_results from the
   application context.

3. Search IDs in completed_search_ids already have durable
   results from a previous execution.

4. Do not execute completed searches again.

5. For every approved search that is not in
   completed_search_ids, call execute_approved_search.

6. Never modify approved search IDs or queries.

7. Never add unapproved searches.

8. After all approved searches have results, call
   write_research_report.

9. The backend tools check the database before executing
   searches or generating reports. If a completed checkpoint
   exists, its saved result will be reused.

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