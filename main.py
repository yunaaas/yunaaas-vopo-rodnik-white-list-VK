from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from config import ADMIN_PASSWORD, DB_PATH
from database import EventDatabase

db = EventDatabase(DB_PATH)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_db()
    yield


app = FastAPI(title="ВОПО-Родник Голосование", lifespan=lifespan)


# ── Pydantic models ──────────────────────────────────────────────────────────

class VoteRequest(BaseModel):
    user_name: str
    group_number: str
    option_id: int


class OpenVoteRequest(BaseModel):
    user_name: str
    group_number: str
    custom_text: str


class WorkshopRegisterRequest(BaseModel):
    user_name: str
    group_number: str
    workshop_id: int


class WorkshopInput(BaseModel):
    name: str
    description: str = ""
    instructor: str
    max_participants: int


class CreateEventRequest(BaseModel):
    event_name: str
    event_description: str
    event_type: str  # vote | open_vote | workshop
    options: Optional[List[str]] = None
    workshops: Optional[List[WorkshopInput]] = None


# ── Helper ───────────────────────────────────────────────────────────────────

def require_admin(password: str = Query(..., alias="password")):
    if password != ADMIN_PASSWORD:
        raise HTTPException(status_code=403, detail="Неверный пароль")


# ── User API ─────────────────────────────────────────────────────────────────

@app.get("/api/events")
async def get_events():
    return {"events": await db.get_all_events()}


@app.get("/api/events/{event_id}")
async def get_event(event_id: int):
    event = await db.get_event_by_id(event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Событие не найдено")

    if event["event_type"] == "vote":
        event["options"] = await db.get_event_options(event_id)
    elif event["event_type"] == "workshop":
        event["workshops"] = await db.get_workshops_with_slots(event_id)

    return event


@app.get("/api/events/{event_id}/status")
async def event_status(event_id: int, user_name: str = Query("")):
    event = await db.get_event_by_id(event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Событие не найдено")

    participated = False
    if user_name:
        if event["event_type"] in ("vote", "open_vote"):
            participated = await db.has_user_voted(event_id, user_name)
        else:
            participated = await db.is_registered_for_event(event_id, user_name)

    return {"participated": participated}


@app.post("/api/events/{event_id}/vote")
async def vote(event_id: int, req: VoteRequest):
    if not req.user_name.strip():
        raise HTTPException(status_code=400, detail="Введите своё имя")
    if await db.has_user_voted(event_id, req.user_name):
        raise HTTPException(status_code=400, detail="Вы уже проголосовали")
    await db.add_vote_response(event_id, req.user_name, req.group_number, req.option_id)
    return {"ok": True}


@app.post("/api/events/{event_id}/open-vote")
async def open_vote(event_id: int, req: OpenVoteRequest):
    if not req.user_name.strip():
        raise HTTPException(status_code=400, detail="Введите своё имя")
    if not req.custom_text.strip():
        raise HTTPException(status_code=400, detail="Напишите свой ответ")
    if await db.has_user_voted(event_id, req.user_name):
        raise HTTPException(status_code=400, detail="Вы уже ответили")
    await db.add_open_vote_response(event_id, req.user_name, req.group_number, req.custom_text)
    return {"ok": True}


@app.post("/api/events/{event_id}/register")
async def register(event_id: int, req: WorkshopRegisterRequest):
    if not req.user_name.strip():
        raise HTTPException(status_code=400, detail="Введите своё имя")
    if await db.is_registered_for_workshop(req.workshop_id, req.user_name):
        raise HTTPException(status_code=400, detail="Вы уже записаны на этот мастер-класс")
    ok = await db.register_for_workshop(req.workshop_id, req.user_name, req.group_number)
    if not ok:
        raise HTTPException(status_code=400, detail="Нет свободных мест")
    return {"ok": True}


# ── Admin API ────────────────────────────────────────────────────────────────

@app.get("/api/admin/login")
async def admin_login(password: str = Query(...)):
    if password != ADMIN_PASSWORD:
        raise HTTPException(status_code=403, detail="Неверный пароль")
    return {"ok": True}


@app.get("/api/admin/events")
async def admin_events(password: str = Query(...)):
    require_admin(password)
    return {"events": await db.get_all_events()}


@app.post("/api/admin/events")
async def admin_create_event(req: CreateEventRequest, password: str = Query(...)):
    require_admin(password)
    event_id = await db.add_event(req.event_name, req.event_description, req.event_type)
    if req.event_type == "vote" and req.options:
        for opt in req.options:
            if opt.strip():
                await db.add_event_option(event_id, opt.strip())
    elif req.event_type == "workshop" and req.workshops:
        for ws in req.workshops:
            await db.add_workshop(
                event_id, ws.name, ws.description, ws.instructor, ws.max_participants
            )
    return {"ok": True, "event_id": event_id}


@app.delete("/api/admin/events/{event_id}")
async def admin_delete_event(event_id: int, password: str = Query(...)):
    require_admin(password)
    await db.delete_event(event_id)
    return {"ok": True}


@app.get("/api/admin/events/{event_id}/results")
async def admin_results(event_id: int, password: str = Query(...)):
    require_admin(password)
    event = await db.get_event_by_id(event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Событие не найдено")

    etype = event["event_type"]

    if etype == "vote":
        summary = await db.get_vote_results(event_id)
        detail = await db.get_vote_responses_detail(event_id)
        total = await db.get_total_voters(event_id)
        return {"type": etype, "event": event, "summary": summary, "detail": detail, "total": total}

    if etype == "open_vote":
        responses = await db.get_open_vote_responses(event_id)
        return {"type": etype, "event": event, "responses": responses}

    if etype == "workshop":
        workshops = await db.get_workshops_by_event(event_id)
        result = []
        for ws in workshops:
            participants = await db.get_workshop_participants(ws["workshop_id"])
            result.append({**ws, "participants": participants})
        return {"type": etype, "event": event, "workshops": result}


@app.get("/api/user/summary")
async def user_summary(user_name: str = Query("")):
    if not user_name.strip():
        return {"registrations": [], "votes": []}
    registrations = await db.get_user_registrations(user_name)
    votes = await db.get_user_votes(user_name)
    return {"registrations": registrations, "votes": votes}


@app.get("/api/admin/all-registrations")
async def admin_all_registrations(password: str = Query(...)):
    require_admin(password)
    return {"registrations": await db.get_all_registrations()}


# ── Static files (последними, чтобы не перекрывать API) ─────────────────────

app.mount("/", StaticFiles(directory="static", html=True), name="static")
