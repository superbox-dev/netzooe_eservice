# Copyright 2026 Michael Hacker
# SPDX-License-Identifier: Apache-2.0
"""Helpers shared by the modules of the Netz OÖ eService integration."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING
from typing import NamedTuple

from .const import MAX_PARALLEL_REQUESTS
from .const import SHORT_DEVICE_ID_PATTERN

if TYPE_CHECKING:
    import re
    from collections.abc import Awaitable
    from collections.abc import Callable
    from collections.abc import Iterable
    from datetime import date


class DateRange(NamedTuple):
    """First and last day of a time range."""

    date_from: date
    date_to: date

    def days(self) -> list[date]:
        """Return all days of the time range."""
        return [self.date_from + timedelta(days=offset) for offset in range((self.date_to - self.date_from).days + 1)]

    def intersection(self, other: DateRange) -> DateRange | None:
        """Return the days of both time ranges, or `None` if they have no day in common."""
        date_from: date = max(self.date_from, other.date_from)
        date_to: date = min(self.date_to, other.date_to)
        return DateRange(date_from, date_to) if date_from <= date_to else None


def short_device_id(device_id: str) -> str:
    """Return the short form of a meter point or energy community ID, e.g. for device names."""
    match: re.Match[str] | None = SHORT_DEVICE_ID_PATTERN.search(device_id)
    return match.group(1) if match else device_id


async def async_gather_limited[T](requests: Iterable[Callable[[], Awaitable[T]]], /) -> list[T]:
    """Run the requests concurrently, but at most MAX_PARALLEL_REQUESTS at the same time."""
    semaphore: asyncio.Semaphore = asyncio.Semaphore(MAX_PARALLEL_REQUESTS)

    # Create the coroutine only when the request starts, a task cancelled before it started
    # would otherwise leave the coroutine unawaited.
    async def limited(request: Callable[[], Awaitable[T]]) -> T:
        """Run a request as soon as the semaphore allows it."""
        async with semaphore:
            return await request()

    tasks: list[asyncio.Task[T]] = [asyncio.create_task(limited(request)) for request in requests]

    try:
        return await asyncio.gather(*tasks)
    finally:
        # If a request fails, cancel the remaining ones (e.g. no further logins with rejected credentials).
        for task in tasks:
            task.cancel()
