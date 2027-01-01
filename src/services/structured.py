from dataclasses import replace
from datetime import datetime, time, timedelta

from ..core.dates import day_period
from ..core.models import Evidence
from ..core.permissions import PermissionService


SALES_METRICS = {
    "calls": ("crmcalls", "callDate", "Calls logged"),
    "meetings": ("crmmeetings", "startTime", "Meeting records"),
    "leads": ("crmleads", "createdAt", "New leads"),
    "quotes": ("crmquotes", "createdAt", "New quotes"),
    "orders": ("crmorders", "createdAt", "New orders"),
    "opportunities": ("crmopportunities", "createdAt", "New opportunities"),
}


class StructuredQueries:
    def __init__(self, database, existing_handlers=None):
        self.database = database
        self.handlers = {
            "sales_activity": self.sales,
            "sales_counts": self.sales,
            "attendance": self.attendance,
            "leave_balance": self.leave_balance,
            "next_holiday": self.next_holiday,
            "open_tasks": self.open_tasks,
            "today_summary": self.today_summary,
            "overdue_invoices": self.overdue_invoices,
        }
        self.handlers.update(existing_handlers or {})

    def execute(self, plan, user, today):
        PermissionService.tenant_filter(user)
        if plan.action in {"sales_activity", "sales_counts"}:
            PermissionService.require(user, "sales")
        if plan.action == "overdue_invoices":
            PermissionService.require(user, "accounting")
        return self.handlers[plan.action](plan, user, today)

    def sales(self, plan, user, today):
        scope = PermissionService.tenant_filter(user)
        metrics = plan.metrics or tuple(SALES_METRICS)
        evidence = []
        for metric in metrics:
            collection, time_field, label = SALES_METRICS[metric]
            query = {**scope, time_field: plan.period.bounds}
            count = self.database[collection].count_documents(query)
            text = f"{count} for {plan.period.label}."
            if metric == "meetings" and count:
                complete = self.database[collection].count_documents({**query, "status": "COMPLETED"})
                text += f" {complete} marked completed."
            evidence.append(Evidence(label, text, f"{collection}.{time_field}"))
        return evidence

    def attendance(self, plan, user, today):
        scope = PermissionService.tenant_filter(user)
        days = (plan.period.end - plan.period.start).days
        # Legacy workbook attendance dates are strings in day/month/year format.
        dates = [(plan.period.start + timedelta(days=offset)).strftime("%d/%m/%Y")
                 for offset in range(days)]
        rows = list(self.database["attendances"].find(
            {**scope, "userId": user.id, "date": {"$in": dates}},
            {"date": 1, "status": 1, "totalHours": 1},
        ))
        if rows:
            hours = sum(row.get("totalHours") or 0 for row in rows)
            text = f"{hours:g} recorded hours across {len(rows)} attendance entries for {plan.period.label}."
        else:
            text = f"No attendance entries for {plan.period.label}."
        return [Evidence("Your attendance", text, "attendances")]

    def leave_balance(self, plan, user, today):
        scope = PermissionService.tenant_filter(user)
        row = self.database["users"].find_one(
            {**scope, "_id": user.id, "status": "ACTIVE"},
            {"casualLeaveBalance": 1, "earnedLeaveBalance": 1},
        ) or {}
        casual = row.get("casualLeaveBalance")
        earned = row.get("earnedLeaveBalance")
        return [Evidence("Your leave balance", f"Casual: {casual if casual is not None else 'unavailable'}. "
                         f"Earned: {earned if earned is not None else 'unavailable'}.", "users")]

    def next_holiday(self, plan, user, today):
        scope = PermissionService.tenant_filter(user)
        row = self.database["holidays"].find_one(
            {**scope, "date": {"$gte": datetime.combine(today, time.min)}},
            {"name": 1, "date": 1}, sort=[("date", 1)],
        )
        text = f"{row['name']} on {row['date'].date()}." if row else "No upcoming holiday recorded."
        return [Evidence("Next holiday", text, "holidays")]

    def open_tasks(self, plan, user, today):
        scope = {**PermissionService.tenant_filter(user), "assignedTo": user.id}
        evidence = []
        sources = [("projecttasks", ["TODO", "IN_PROGRESS"])]
        if "sales" in user.groups:
            sources.append(("crmtasks", ["OPEN", "IN_PROGRESS"]))
        for source, statuses in sources:
            query = {**scope, "status": {"$in": statuses}}
            count = self.database[source].count_documents(query)
            rows = list(self.database[source].find(query, {"title": 1}).sort("_id", 1).limit(5))
            titles = ", ".join(row["title"] for row in rows if row.get("title"))
            evidence.append(Evidence("Your open tasks", f"{count} open. {titles}".strip(), source))
        return evidence

    def overdue_invoices(self, plan, user, today):
        scope = PermissionService.tenant_filter(user)
        count = self.database["fininvoices"].count_documents({**scope, "status": "OVERDUE"})
        return [Evidence("Overdue invoices", f"{count} currently marked overdue.", "fininvoices")]

    def today_summary(self, plan, user, today):
        attendance_plan = replace(plan, period=day_period(today))
        return (
            self.attendance(attendance_plan, user, today)
            + self.leave_balance(plan, user, today)
            + self.open_tasks(plan, user, today)
            + self.next_holiday(plan, user, today)
        )
