"""
Обчислення дат повторюваних подій ("постійно повторювана подія").

Ітеративний, але обмежений (MAX_ITER) алгоритм — достатньо швидкий для
локального однокористувацького застосунку на слабких машинах і простий
для перевірки коректності юніт-тестами.
"""
from datetime import date, timedelta
import calendar

MAX_ITER = 50000


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    day = min(d.day, calendar.monthrange(y, m)[1])
    return date(y, m, day)


def _add_years(d: date, years: int) -> date:
    y = d.year + years
    if d.month == 2 and d.day == 29 and not calendar.isleap(y):
        return date(y, 2, 28)
    return date(y, d.month, d.day)


def generate_occurrences(anchor, rule, interval, end_date, count, weekdays, range_start, range_end):
    """
    anchor, end_date, range_start, range_end -- datetime.date (end_date може бути None)
    rule -- "daily" | "weekly" | "monthly" | "yearly"
    interval -- ціле число >= 1 ("кожні N ...")
    count -- ціле число >= 1, або None/0 (без обмеження за кількістю)
    weekdays -- список 0..6 (0=понеділок) для weekly, або порожній список
                (порожній => той самий день тижня, що й anchor)

    Повертає відсортований список дат (date) у межах [range_start, range_end].
    """
    interval = max(1, interval or 1)
    if range_end < anchor:
        return []
    results = []

    if rule == "daily":
        idx = 0
        iters = 0
        cur = anchor
        while cur <= range_end and iters < MAX_ITER:
            if count and idx >= count:
                break
            if end_date and cur > end_date:
                break
            if cur >= range_start:
                results.append(cur)
            cur += timedelta(days=interval)
            idx += 1
            iters += 1

    elif rule == "weekly":
        wdays = sorted(set(weekdays)) if weekdays else [anchor.weekday()]
        week_start = anchor - timedelta(days=anchor.weekday())
        idx = 0
        iters = 0
        stop = False
        while week_start <= range_end and not stop and iters < MAX_ITER:
            for wd in wdays:
                d = week_start + timedelta(days=wd)
                if d < anchor:
                    continue
                if count and idx >= count:
                    stop = True
                    break
                if end_date and d > end_date:
                    stop = True
                    break
                idx += 1
                if range_start <= d <= range_end:
                    results.append(d)
            week_start += timedelta(weeks=interval)
            iters += 1

    elif rule == "monthly":
        idx = 0
        iters = 0
        while iters < MAX_ITER:
            cur = _add_months(anchor, idx * interval)
            if cur > range_end:
                break
            if count and idx >= count:
                break
            if end_date and cur > end_date:
                break
            if cur >= range_start:
                results.append(cur)
            idx += 1
            iters += 1

    elif rule == "yearly":
        idx = 0
        iters = 0
        while iters < MAX_ITER:
            cur = _add_years(anchor, idx * interval)
            if cur > range_end:
                break
            if count and idx >= count:
                break
            if end_date and cur > end_date:
                break
            if cur >= range_start:
                results.append(cur)
            idx += 1
            iters += 1

    results.sort()
    return results
