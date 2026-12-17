import asyncio, random
from datetime import date
import httpx
from .config import settings

class ProductionCalendar:
    def __init__(self):
        self.client = httpx.AsyncClient(base_url=settings.calendar_base_url,
            timeout=httpx.Timeout(settings.calendar_read_timeout, connect=settings.calendar_connect_timeout))
        self.cache: dict[date, tuple[bool, bool]] = {}

    async def close(self): await self.client.aclose()

    async def is_working_day(self, day: date) -> tuple[bool,bool]:
        for attempt in range(3):
            try:
                response = await self.client.get("/"+day.strftime("%Y%m%d"))
                if response.status_code >= 500: raise httpx.HTTPStatusError("upstream",request=response.request,response=response)
                if 400 <= response.status_code < 500:
                    result = (day.weekday() < 5, True)
                    self.cache[day] = result
                    return result
                response.raise_for_status()
                value = response.text.strip()
                if value not in {"0","1"}:
                    self.cache[day] = (False, False)
                    return False, False
                result = value == "0"
                self.cache[day] = (result, False)
                return result, False
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError):
                if attempt < 2: await asyncio.sleep((0.15 * (2**attempt)) + random.random()*0.1)
        # Fail-open rule: weekdays are treated as working.
        result = (day.weekday() < 5, True)
        self.cache[day] = result
        return result
