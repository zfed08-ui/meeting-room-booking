import base64, hashlib, hmac, json, time
from fastapi import Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from .db import get_session
from .models import User
from .config import settings
from .domain import DomainError

bearer = HTTPBearer(auto_error=False)
def password_hash(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

def issue_token(user: User) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"sub":user.id,"exp":int(time.time())+86400}).encode()).decode().rstrip("=")
    sig = hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return payload+"."+sig

async def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer), session: AsyncSession = Depends(get_session)):
    if not creds:
        raise DomainError(401,"UNAUTHORIZED","Требуется авторизация")
    try:
        payload, sig = creds.credentials.split(".",1)
        expected = hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected): raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(payload+"="*(-len(payload)%4)))
        if data["exp"] < time.time(): raise ValueError()
        user = await session.get(User, int(data["sub"]))
        if not user: raise ValueError()
        return user
    except Exception:
        raise DomainError(401,"UNAUTHORIZED","Недействительный токен")
