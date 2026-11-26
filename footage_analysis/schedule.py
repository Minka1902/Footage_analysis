from datetime import time

DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ALL_DAYS = list(range(7))


def parse_days(text):
    text = text.strip().lower()
    if text in ("", "all", "every", "daily"):
        return ALL_DAYS
    days = set()
    for part in text.replace(" ", "").split(","):
        if "-" in part:
            first, last = (DAY_NAMES.index(name[:3]) for name in part.split("-", 1))
            span = (last - first) % 7
            days.update((first + offset) % 7 for offset in range(span + 1))
        else:
            days.add(DAY_NAMES.index(part[:3]))
    return sorted(days)


def parse_clock(text):
    hours, minutes = text.strip().split(":")
    value = time(int(hours), int(minutes))
    return f"{value.hour:02d}:{value.minute:02d}"


def format_days(days):
    return "all" if sorted(days) == ALL_DAYS else ",".join(DAY_NAMES[day] for day in sorted(days))


def minutes_of(clock):
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def window_active(window, moment):
    start = minutes_of(window["start"])
    end = minutes_of(window["end"])
    now = moment.hour * 60 + moment.minute
    weekday = moment.weekday()
    days = window["days"]
    if start == end:
        return weekday in days
    if start < end:
        return weekday in days and start <= now < end
    if now >= start:
        return weekday in days
    return now < end and (weekday - 1) % 7 in days


class Schedule:
    def __init__(self, windows, zone_names):
        self.windows = windows
        self.zone_names = list(zone_names)

    def ignored_zones(self, moment):
        ignored = set()
        for window in self.windows:
            if window_active(window, moment):
                ignored.update(window.get("zones") or self.zone_names)
        return ignored

    def all_ignored(self, ignored):
        return bool(self.zone_names) and ignored.issuperset(self.zone_names)
