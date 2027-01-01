import calendar
import re
from datetime import date, datetime, timedelta, timezone

from .models import Period


RELATIVE_PERIOD = re.compile(
    r"\b(day before yesterday|yesterday|today|this month|last month|last week|this week)\b",
    re.IGNORECASE,
)


def india_today():
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date()


def day_period(day):
    return Period(day, day + timedelta(days=1))


class DateParser:
    MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
    MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})

    def parse(self, question, today):
        q = question.lower()
        iso = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", q)
        numeric = re.findall(r"\b\d{1,2}/\d{1,2}/\d{4}\b", q)
        names = "|".join(sorted(self.MONTHS, key=len, reverse=True))
        named = re.findall(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({names})(?:\s+(\d{{4}}))?\b", q)
        relative = RELATIVE_PERIOD.findall(q)
        if len(iso) + len(numeric) + len(named) + len(relative) > 1:
            raise ValueError("Please ask about one date or supported period at a time.")
        try:
            if iso:
                return day_period(date.fromisoformat(iso[0]))
            if numeric:
                return day_period(datetime.strptime(numeric[0], "%d/%m/%Y").date())
            if named:
                day, month, year = named[0]
                return day_period(date(int(year or today.year), self.MONTHS[month], int(day)))
        except (ValueError, OverflowError) as error:
            raise ValueError("Please provide a valid date.") from error

        if not relative:
            return None
        value = relative[0]
        if value == "day before yesterday":
            return day_period(today - timedelta(days=2))
        if value == "yesterday":
            return day_period(today - timedelta(days=1))
        if value == "today":
            return day_period(today)
        if value in {"this week", "last week"}:
            monday = today - timedelta(days=today.weekday())
            start = monday if value == "this week" else monday - timedelta(days=7)
            return Period(start, start + timedelta(days=7))
        first = today.replace(day=1)
        if value == "last month":
            return Period((first - timedelta(days=1)).replace(day=1), first)
        next_month = (first + timedelta(days=32)).replace(day=1)
        return Period(first, next_month)
