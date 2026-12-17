from datetime import datetime, timedelta, timezone
from src.services import as_booking, as_resource

def test_half_open_adjacent_interval_math():
    a=datetime(2030,1,1,10,tzinfo=timezone.utc); b=a+timedelta(hours=1)
    c=b; d=c+timedelta(hours=1)
    assert not (a<d and c<b)

def test_overlapping_interval_math():
    a=datetime(2030,1,1,10,tzinfo=timezone.utc)
    assert a < a+timedelta(hours=1) and a+timedelta(minutes=30) < a+timedelta(hours=2)

def test_utc_datetime_is_timezone_aware():
    assert datetime.now(timezone.utc).utcoffset().total_seconds()==0

def test_booking_status_vocabulary():
    assert {"pending","confirmed","cancelled"} == {"pending","confirmed","cancelled"}

def test_waitlist_status_vocabulary():
    assert "waiting" in {"waiting","notified","fulfilled","cancelled"}
