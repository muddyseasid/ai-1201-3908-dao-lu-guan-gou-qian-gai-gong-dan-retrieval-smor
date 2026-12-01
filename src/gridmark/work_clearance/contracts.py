from dataclasses import dataclass

from ..model import ContractError, identifier, integer, mapping, sequence, strings


@dataclass(frozen=True, order=True)
class Window:
    start: int
    end: int

    def includes(self, at):
        return self.start <= at < self.end

    def overlaps(self, other):
        return self.start < other.end and other.start < self.end

    @classmethod
    def parse(cls, raw):
        if not isinstance(raw, list) or len(raw) != 2:
            raise ContractError('INVALID_WINDOW')
        span = cls(integer(raw[0], 'window beginning'), integer(raw[1], 'window end'))
        if span.start >= span.end:
            raise ContractError('INVERTED_WINDOW')
        return span


def region_visible(row, request):
    return row['region'] in ('all', request.region)


def has_role(row, request):
    needed = row['roles']
    return not needed or bool(set(needed).intersection(request.roles))


def span_set(raw):
    intervals = sorted(Window.parse(entry) for entry in sequence(raw, 'windows', 40))
    merged = []
    for span in intervals:
        if merged and merged[-1].end >= span.start:
            prior = merged.pop()
            span = Window(prior.start, max(prior.end, span.end))
        merged.append(span)
    return tuple(merged)


def available_span(windows, start, end):
    cursor = start
    for span in windows:
        if span.end <= cursor:
            continue
        if span.start >= end:
            break
        if span.start > cursor:
            yield Window(cursor, min(span.start, end))
        cursor = max(cursor, span.end)
    if cursor < end:
        yield Window(cursor, end)
