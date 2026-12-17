from datetime import datetime, date, time, timedelta, timezone
from uuid import UUID
import hashlib, json
from sqlalchemy import select, func, update, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from .models import User, Resource, Booking, Idempotency, WaitlistEntry
from .domain import DomainError
from .security import password_hash
from .calendar import ProductionCalendar

def as_resource(r):
    return {"id":r.id,"name":r.name,"capacity":r.capacity,"is_active":r.is_active,"created_at":r.created_at}
def as_booking(b):
    return {"id":b.id,"resource_id":b.resource_id,"user_id":b.user_id,"starts_at":b.starts_at,"ends_at":b.ends_at,"status":b.status,"comment":b.comment,"created_at":b.created_at,"calendar_data_stale":b.calendar_data_stale}
def fail(status, code, message, field=""):
    raise DomainError(status,code,message,[{"field":field,"issue":"business_rule","message":message}] if field else [])

async def seed(session):
    for name,pwd,role in [("alice","alice-secret","employee"),("bob","bob-secret","employee"),("admin","admin-secret","admin")]:
        exists=await session.scalar(select(User).where(User.username==name))
        if not exists: session.add(User(username=name,password_hash=password_hash(pwd),role=role))
    await session.commit()

async def create_resource(session,user,payload):
    if user.role!="admin": fail(403,"FORBIDDEN","Только администратор может создавать переговорки")
    r=Resource(**payload); session.add(r); await session.commit(); await session.refresh(r); return as_resource(r)

async def list_resources(session,limit,offset):
    rows=(await session.scalars(select(Resource).order_by(Resource.id).limit(limit).offset(offset))).all()
    total=await session.scalar(select(func.count()).select_from(Resource))
    return {"data":[as_resource(x) for x in rows],"pagination":{"total":total,"limit":limit,"offset":offset,"has_more":offset+len(rows)<total}}

async def create_booking(session,user,payload,key,calendar:ProductionCalendar):
    body_hash=hashlib.sha256(json.dumps(payload,sort_keys=True,default=str).encode()).hexdigest()
    prior=await session.scalar(select(Idempotency).where(Idempotency.user_id==user.id,Idempotency.key==str(key)))
    if prior:
        if prior.body_hash!=body_hash: fail(409,"IDEMPOTENCY_MISMATCH","Ключ уже использован с другим запросом")
        if prior.booking_id:
            b=await session.get(Booking,prior.booking_id)
            if b: return as_booking(b), False
    start=payload["starts_at"]; end=payload["ends_at"]
    if start.tzinfo is None or end.tzinfo is None: fail(422,"VALIDATION_ERROR","Укажите часовой пояс","starts_at")
    if end<=start: fail(422,"VALIDATION_ERROR","Окончание должно быть позже начала","ends_at")
    duration=(end-start).total_seconds()/60
    if duration<15 or duration>480: fail(422,"VALIDATION_ERROR","Длительность должна быть от 15 минут до 8 часов","ends_at")
    if start.minute%15 or start.second or start.microsecond: fail(422,"VALIDATION_ERROR","Начало должно быть кратно 15 минутам","starts_at")
    if start.astimezone(timezone.utc)<=datetime.now(timezone.utc): fail(422,"VALIDATION_ERROR","Нельзя бронировать прошлое время","starts_at")
    resource=await session.get(Resource,payload["resource_id"])
    if not resource: fail(404,"NOT_FOUND","Переговорка не найдена")
    if not resource.is_active: fail(409,"RESOURCE_INACTIVE","Переговорка неактивна")
    active=await session.scalar(select(func.count()).select_from(Booking).where(Booking.user_id==user.id,Booking.status.in_(["pending","confirmed"])))
    if active>=5: fail(409,"BOOKING_LIMIT_REACHED","Достигнут лимит активных броней")
    working,stale=await calendar.is_working_day(start.date())
    if not working: fail(422,"NON_WORKING_DAY","Дата не является рабочим днём","starts_at")
    idem=Idempotency(user_id=user.id,key=str(key),body_hash=body_hash)
    session.add(idem)
    b=Booking(resource_id=resource.id,user_id=user.id,starts_at=start,ends_at=end,status="pending",comment=payload.get("comment"),calendar_data_stale=stale)
    session.add(b)
    try:
        await session.flush()
        idem.booking_id=b.id
        await session.commit()
        await session.refresh(b)
        return as_booking(b), True
    except IntegrityError:
        await session.rollback()
        fail(409,"SLOT_TAKEN","Это время уже занято")

async def get_booking(session,user,bid):
    b=await session.get(Booking,bid)
    if not b: fail(404,"NOT_FOUND","Бронь не найдена")
    if b.user_id!=user.id and user.role!="admin": fail(403,"FORBIDDEN","Нет доступа к этой брони")
    return as_booking(b)

async def transition(session,user,bid,target):
    b=await session.get(Booking,bid)
    if not b: fail(404,"NOT_FOUND","Бронь не найдена")
    if b.user_id!=user.id: fail(403,"FORBIDDEN","Изменять бронь может только владелец")
    if b.status!="pending": fail(409,"INVALID_STATE","Недопустимый переход статуса")
    b.status=target
    await session.commit(); await session.refresh(b); return as_booking(b)

async def list_bookings(session,user,resource_id=None,status=None,limit=20,offset=0,sort="starts_at"):
    allowed={"starts_at","created_at","ends_at","id"}
    if sort not in allowed: fail(400,"INVALID_REQUEST","Недопустимое поле сортировки")
    q=select(Booking).where(Booking.user_id==user.id)
    if resource_id is not None:q=q.where(Booking.resource_id==resource_id)
    if status:q=q.where(Booking.status==status)
    total=await session.scalar(select(func.count()).select_from(q.subquery()))
    rows=(await session.scalars(q.order_by(getattr(Booking,sort)).limit(min(limit,100)).offset(offset))).all()
    lim=min(limit,100)
    return {"data":[as_booking(x) for x in rows],"pagination":{"total":total,"limit":lim,"offset":offset,"has_more":offset+len(rows)<total}}

async def availability(session,rid,day):
    resource=await session.get(Resource,rid)
    if not resource: fail(404,"NOT_FOUND","Переговорка не найдена")
    start=datetime.combine(day,time.min,tzinfo=timezone.utc); end=start+timedelta(days=1)
    rows=(await session.scalars(select(Booking).where(Booking.resource_id==rid,Booking.status.in_(["pending","confirmed"]),Booking.starts_at<end,Booking.ends_at>start))).all()
    busy=[(x.starts_at,x.ends_at) for x in rows]
    slots=[]
    cur=start.replace(hour=9)
    while cur+timedelta(minutes=30)<=start.replace(hour=18):
        nxt=cur+timedelta(minutes=30)
        if not any(cur<b and nxt>a for a,b in busy): slots.append({"starts_at":cur,"ends_at":nxt})
        cur=nxt
    return {"resource_id":rid,"date":day,"slots":slots}

async def join_waitlist(session,user,rid,start,end):
    if end<=start: fail(422,"VALIDATION_ERROR","Некорректный интервал")
    overlap=await session.scalar(select(Booking.id).where(Booking.resource_id==rid,Booking.status.in_(["pending","confirmed"]),Booking.starts_at<end,Booking.ends_at>start))
    if not overlap: fail(409,"SLOT_NOT_TAKEN","Слот свободен — очередь не требуется")
    existing=await session.scalar(select(WaitlistEntry).where(WaitlistEntry.resource_id==rid,WaitlistEntry.user_id==user.id,WaitlistEntry.starts_at==start,WaitlistEntry.ends_at==end,WaitlistEntry.status=="waiting"))
    if existing: fail(409,"WAITLIST_DUPLICATE","Вы уже стоите в очереди")
    entry=WaitlistEntry(resource_id=rid,user_id=user.id,starts_at=start,ends_at=end,status="waiting")
    session.add(entry); await session.commit(); await session.refresh(entry)
    return {"id":entry.id,"resource_id":rid,"starts_at":start,"ends_at":end,"status":entry.status}

async def expire_pending(session):
    await session.execute(update(Booking).where(Booking.status=="pending",Booking.created_at<func.now()-text("interval '15 minutes'")).values(status="cancelled"))
    await session.commit()
