from ..core.dates import india_today
from ..core.models import Answer
from .generation import GenerationError, check_reporting_dates
from .semantic import SearchUnavailable


class Assistant:
    def __init__(self, permissions, router, queries, semantic, generator=None):
        self.permissions = permissions
        self.router = router
        self.queries = queries
        self.semantic = semantic
        self.generator = generator

    def ask(self, question, user, today=None):
        today = today or india_today()
        current_user = self.permissions.refresh(user)
        if len(question) > 2000:
            return Answer("Please keep the question under 2,000 characters.", "clarify")
        plan = self.router.route(question, today)
        if plan.clarification:
            return Answer(plan.clarification, plan.mode)
        if plan.group:
            self.permissions.require(current_user, plan.group)

        facts, notes = [], []
        status = ""
        if plan.mode in {"query", "hybrid"}:
            facts = self.queries.execute(plan, current_user, today)
        if plan.mode in {"semantic", "hybrid"}:
            search_query = question
            if plan.mode == "hybrid":
                search_query = f"{question}\nCRM call notes and customer meeting outcomes"
            try:
                notes = self.semantic.search(
                    search_query, current_user, plan.sources, plan.group, plan.period,
                    overview=plan.mode == "hybrid",
                )
            except SearchUnavailable as error:
                if not facts:
                    return Answer(str(error), plan.mode)
                status = str(error)
            if not notes and not status:
                status = "No matching current notes were found in the vector index."
        evidence = facts + notes
        if not evidence:
            return Answer(status or "No matching records were found.", plan.mode)

        # Keep exact-only answers deterministic and provide an evidence fallback.
        fallback = "\n".join(
            f"[{index}] {item.label}\n{item.text}" for index, item in enumerate(evidence, 1)
        )
        if self.generator is None or plan.mode == "query" or not notes:
            return Answer("\n\n".join(part for part in (fallback, status) if part), plan.mode, evidence)
        try:
            text = self.generator.generate(question, evidence, period=plan.period, action=plan.action)
            if plan.action == "sales_activity" and plan.period:
                check_reporting_dates(text, plan.period)
                counts = "\n".join(
                    f"- {item.label}: {item.text} [{index}]"
                    for index, item in enumerate(facts, 1)
                )
                text = f"Sales activity for {plan.period.label}\n{counts}\n\nCRM notes\n{text}"
        except GenerationError as error:
            text = f"{error}\n\n{fallback}"
        return Answer(text, plan.mode, evidence)
