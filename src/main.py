import asyncio, uuid
from contextlib import asynccontextmanager
from datetime import date, datetime
from fastapi import FastAPI, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from .db import get_session, engine, SessionLocal
from .models import Base, User
from .config import settings
from .security import current_user, issue_token, password_hash
from .domain import DomainError
from .calendar import ProductionCalendar
from . import services

class TokenIn(BaseModel):
    username: str = Field(min_length=1,max_length=64)
    password: str = Field(min_length=1,max_length=128)
class ResourceIn(BaseModel):
    name: str = Field(min_length=1,max_length=120)
    capacity: int = Field(ge=1,le=500)
    is_active: bool = True
class BookingIn(BaseModel):
    resource_id: int = Field(gt=0)
    starts_at: datetime
    ends_at: datetime
    comment: str | None = Field(default=None,max_length=500)
class WaitlistIn(BaseModel):
    resource_id: int
    starts_at: datetime
    ends_at: datetime

calendar_client=None
stop_event=None
async def expiry_worker():
    while not stop_event.is_set():
        try:
            async with SessionLocal() as s: await services.expire_pending(s)
        except Exception:
            pass
        try: await asyncio.wait_for(stop_event.wait(),timeout=30)
        except asyncio.TimeoutError: pass

@asynccontextmanager
async def lifespan(app: FastAPI):
    global calendar_client,stop_event
    calendar_client=ProductionCalendar()
    async with SessionLocal() as s:
        await services.seed(s)
    stop_event=asyncio.Event()
    task=asyncio.create_task(expiry_worker())
    yield
    stop_event.set()
    await task
    await calendar_client.close()
    await engine.dispose()

app=FastAPI(title="Meeting Room Booking API",version="1.0.0",lifespan=lifespan)

@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request.state.request_id="req_"+uuid.uuid4().hex[:12]
    response=await call_next(request)
    response.headers["X-Request-ID"]=request.state.request_id
    return response

@app.exception_handler(DomainError)
async def domain_error_handler(request:Request,exc:DomainError):
    return JSONResponse(status_code=exc.status,content={"error":{"code":exc.code,"message":exc.message,"details":exc.details,"request_id":getattr(request.state,"request_id","unknown")}})
@app.exception_handler(Exception)
async def generic_error_handler(request:Request,exc:Exception):
    return JSONResponse(status_code=500,content={"error":{"code":"INTERNAL_ERROR","message":"Внутренняя ошибка сервиса","details":[],"request_id":getattr(request.state,"request_id","unknown")}})

@app.post("/api/v1/auth/token")
async def token(data:TokenIn,session:AsyncSession=Depends(get_session)):
    user=await session.scalar(select(User).where(User.username==data.username))
    if not user or user.password_hash!=password_hash(data.password):
        raise DomainError(401,"UNAUTHORIZED","Неверный логин или пароль")
    return {"access_token":issue_token(user),"token_type":"bearer"}

@app.get("/api/v1/health")
async def health(): return {"status":"ok"}

@app.post("/api/v1/resources",status_code=201)
async def create_resource(data:ResourceIn,user=Depends(current_user),session=Depends(get_session)):
    return await services.create_resource(session,user,data.model_dump())
@app.get("/api/v1/resources")
async def resources(limit:int=Query(20,ge=1),offset:int=Query(0,ge=0),user=Depends(current_user),session=Depends(get_session)):
    return await services.list_resources(session,min(limit,100),offset)
@app.get("/api/v1/resources/{resource_id}/availability")
async def availability(resource_id:int,date_:date=Query(...,alias="date"),user=Depends(current_user),session=Depends(get_session)):
    return await services.availability(session,resource_id,date_)

@app.post("/api/v1/bookings",status_code=201)
async def create_booking(data:BookingIn,request:Request,idempotency_key:str=Header(...,alias="Idempotency-Key"),user=Depends(current_user),session=Depends(get_session)):
    try: uuid.UUID(idempotency_key)
    except ValueError: raise DomainError(400,"INVALID_REQUEST","Idempotency-Key должен быть UUID")
    body,created=await services.create_booking(session,user,data.model_dump(),idempotency_key,calendar_client)
    response=JSONResponse(status_code=201,content=jsonable(body))
    response.headers["Location"]=f"/api/v1/bookings/{body['id']}"
    return response
@app.get("/api/v1/bookings")
async def bookings(resource_id:int|None=None,status:str|None=None,limit:int=Query(20,ge=1),offset:int=Query(0,ge=0),sort:str="starts_at",user=Depends(current_user),session=Depends(get_session)):
    return await services.list_bookings(session,user,resource_id,status,limit,offset,sort)
@app.get("/api/v1/bookings/{booking_id}")
async def booking(booking_id:int,user=Depends(current_user),session=Depends(get_session)):
    return await services.get_booking(session,user,booking_id)
@app.post("/api/v1/bookings/{booking_id}/confirm")
async def confirm(booking_id:int,user=Depends(current_user),session=Depends(get_session)):
    return await services.transition(session,user,booking_id,"confirmed")
@app.post("/api/v1/bookings/{booking_id}/cancel")
async def cancel(booking_id:int,user=Depends(current_user),session=Depends(get_session)):
    return await services.transition(session,user,booking_id,"cancelled")

@app.post("/api/v1/waitlist",status_code=201)
async def waitlist(data:WaitlistIn,user=Depends(current_user),session=Depends(get_session)):
    return await services.join_waitlist(session,user,data.resource_id,data.starts_at,data.ends_at)

def jsonable(value):
    from fastapi.encoders import jsonable_encoder
    return jsonable_encoder(value)

from fastapi.exceptions import RequestValidationError
@app.exception_handler(RequestValidationError)
async def validation_handler(request:Request,exc:RequestValidationError):
    details=[{"field":".".join(str(x) for x in e.get("loc",())[1:]),"issue":e.get("type","validation"),"message":e.get("msg","Некорректное значение")} for e in exc.errors()]
    return JSONResponse(status_code=422,content={"error":{"code":"VALIDATION_ERROR","message":"Некорректные данные запроса","details":details,"request_id":getattr(request.state,"request_id","unknown")}})
