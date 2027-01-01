import math
import re

from .dates import DateParser
from .models import Plan


# Small local intent catalog. This is not a trained, validated classifier.
INTENTS = {
    "sales_activity": ["what happened yesterday with sales", "brief me on customer activity",
                       "summarize sales calls and meetings", "what did the sales team do"],
    "sales_counts": ["how many sales calls did we make", "count the meetings", "number of new leads"],
    "attendance": ["how many hours did I work", "what was my working duration", "my attendance hours"],
    "leave_balance": ["how many leaves do I have left", "my remaining leave balance"],
    "next_holiday": ["when is our next holiday", "next company holiday"],
    "open_tasks": ["what are my open tasks", "which tasks are assigned to me"],
    "today_summary": ["give me a summary of today", "my daily dashboard summary"],
    "overdue_invoices": ["how many invoices are overdue", "count overdue invoices"],
    "guide": ["how do I change my profile picture", "update my profile photo", "how to apply for leave"],
    "policy": ["what is our work from home policy", "tell me the rules for leave", "what are payment terms"],
    "sales_notes": ["find a customer call about a discount", "what did customers say about payment"],
    "project_notes": ["find a project task about collecting requirements", "which project task mentions testing"],
}


def cosine(a, b):
    size = math.sqrt(sum(x*x for x in a) * sum(y*y for y in b))
    return sum(x*y for x, y in zip(a, b)) / size if size else 0.0


class QueryRouter:
    def __init__(self, embeddings):
        self.embeddings = embeddings
        self.dates = DateParser()
        self.examples = None

    def semantic_intent(self, question):
        if self.examples is None:
            examples = [(intent, text) for intent, texts in INTENTS.items() for text in texts]
            vectors = self.embeddings.embed_documents([text for _, text in examples])
            self.examples = [(intent, vector) for (intent, _), vector in zip(examples, vectors, strict=True)]
        query = self.embeddings.embed_query(question)
        scores = {}
        for intent, vector in self.examples:
            scores[intent] = max(scores.get(intent, -1), cosine(query, vector))
        ranking = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        best, score = ranking[0]
        margin = score - ranking[1][1]
        # Review these starting thresholds against real user questions.
        if score >= 0.58 and margin >= 0.05:
            return best, f"intent cosine {score:.3f}"
        return None, "unclear intent"

    def classify(self, question):
        q = question.lower()

        def word(pattern):
            return re.search(pattern, q) is not None

        # Run the supported rules first, then try local intent similarity.
        if word(r"\b(profile|avatar)\b") and word(r"\b(photo|picture|image|avatar)\b"):
            return "guide", "profile guide rule"
        if "leave" in q and word(r"\b(apply|request|submit)\b") and not word(r"\b(policy|rules|balance)\b"):
            return "guide", "leave guide rule"
        if "discount" in q and word(r"\bcalls?\b"):
            return "sales_notes", "CRM notes rule"
        if word(r"\b(policy|rules|payment terms|travel claims?|discount approval)\b") or "work from home" in q or "wfh" in q:
            return "policy", "policy rule"
        if word(r"\b(hours?|attendance|working duration)\b") and word(r"\b(i|my|me)\b"):
            return "attendance", "personal attendance rule"
        sales = word(r"\b(sales|crm|customer activity|sales team|calls?|meetings?|leads?|quotes?|orders?|opportunities)\b")
        if sales and word(r"\b(how many|count|number of)\b"):
            return "sales_counts", "exact sales count rule"
        if sales and word(r"\b(happened|summary|summarize|overview|update|activity|what did|how did|brief|report)\b"):
            return "sales_activity", "sales activity rule"
        if "leave" in q and word(r"\b(balance|left|remaining)\b"):
            return "leave_balance", "leave balance rule"
        if "holiday" in q and word(r"\b(next|upcoming)\b"):
            return "next_holiday", "holiday rule"
        if "tasks" in q and "my" in q and word(r"\b(open|pending)\b"):
            return "open_tasks", "own tasks rule"
        if "summary" in q and "today" in q:
            return "today_summary", "daily summary rule"
        if "invoice" in q and "overdue" in q:
            return "overdue_invoices", "overdue invoice rule"
        if word(r"\bcalls?\b") or (word(r"\bmeetings?\b") and "customer" in q):
            return "sales_notes", "CRM notes rule"
        if "project" in q and "task" in q:
            return "project_notes", "project notes rule"
        return self.semantic_intent(question)

    def route(self, question, today):
        if not question.strip():
            return Plan("clarify", "unknown", clarification="Enter a question.")
        intent, reason = self.classify(question)
        if intent is None:
            return Plan("clarify", "unknown", clarification="I could not identify a supported task. Please rephrase.", route_reason=reason)
        try:
            period = self.dates.parse(question, today)
        except ValueError as error:
            return Plan("clarify", intent, clarification=str(error), route_reason=reason)
        if intent in {"sales_activity", "sales_counts", "attendance"} and not period:
            return Plan("clarify", intent, clarification="Which date or period? For example, yesterday or 2026-11-17.", route_reason=reason)
        if intent in {"sales_activity", "sales_counts"}:
            names = {"calls": "calls?", "meetings": "meetings?", "leads": "leads?",
                     "quotes": "quotes?", "orders": "orders?", "opportunities": "opportunit(?:y|ies)"}
            metrics = tuple(name for name, pattern in names.items()
                            if re.search(rf"\b{pattern}\b", question, re.IGNORECASE))
            if intent == "sales_activity":
                metrics = ()
            return Plan("hybrid" if intent == "sales_activity" else "query", intent, period,
                        ("crmcalls", "crmmeetings"), "sales", route_reason=reason, metrics=metrics)
        if intent == "guide":
            return Plan("semantic", intent, sources=("user_guides",), group="common", route_reason=reason)
        if intent == "sales_notes":
            return Plan("semantic", intent, period, ("crmcalls", "crmmeetings"), "sales", route_reason=reason)
        if intent == "project_notes":
            return Plan("semantic", intent, period, sources=("projecttasks",), group="projects", route_reason=reason)
        if intent == "policy":
            q = question.lower()
            group = None
            if any(text in q for text in ("payment terms", "travel claim", "accounting", "finance")):
                group = "accounting"
            elif any(text in q for text in ("discount", "sales policy")):
                group = "sales"
            return Plan("semantic", intent, sources=("kbarticles",), group=group, route_reason=reason)
        if period and intent in {"leave_balance", "next_holiday", "open_tasks", "overdue_invoices"}:
            return Plan("clarify", intent, clarification="This demo only supports the current value for this task, not historical snapshots.", route_reason=reason)
        return Plan("query", intent, period, group="accounting" if intent == "overdue_invoices" else None, route_reason=reason)
