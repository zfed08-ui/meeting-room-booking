import pytest
from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4

@pytest.fixture
def slot_payload():
    def make(resource_id):
        day=date.today()+timedelta(days=14)
        while day.weekday()>=5: day+=timedelta(days=1)
        start=datetime.combine(day,time(10),tzinfo=timezone.utc)
        return {"resource_id":resource_id,"starts_at":start.isoformat(),"ends_at":(start+timedelta(hours=1)).isoformat()}
    return make

@pytest.fixture
def idem():
    def make(): return {"Idempotency-Key":str(uuid4())}
    return make
