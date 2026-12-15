from __future__ import annotations

import datetime as dt
import hmac
import io
import re
from pathlib import Path
from uuid import uuid4

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .calc import analyze
from .config import settings
from .excel_export import build_xlsx
from .parser import load_rows
from .store import clear as store_clear
from .store import clear_private, get_latest, get_private_latest, set_latest, set_private_latest

BASE = Path(__file__).parent
STATIC = BASE / "static"

app = FastAPI(title="Кадры — контроль присутствия", docs_url=None, redoc_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    max_age=settings.session_hours * 3600,
    same_site="lax",
)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def prevent_stale_ui(request: Request, call_next):
    """Не позволяем браузеру смешивать HTML и JS от разных версий приложения."""
    response = await call_next(request)
    if request.url.path.startswith(("/static/", "/api/")) or request.url.path in {
        "/",
        "/hr",
        "/hr/private",
        "/login",
    }:
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


def _user(request: Request) -> str | None:
    return request.session.get("user")


def _require(request: Request) -> None:
    if not _user(request):
        raise HTTPException(status_code=401, detail="Требуется вход")


# --------------------------------------------------------------------------- #
# Страницы
# --------------------------------------------------------------------------- #
@app.get("/")
def home():
    """Публичная страница для сотрудников: во сколько я пришёл / когда уйти."""
    return FileResponse(STATIC / "employee.html")


@app.get("/hr")
def hr_page(request: Request):
    if not _user(request):
        return RedirectResponse("/login", status_code=302)
    return FileResponse(STATIC / "index.html")


@app.get("/hr/private")
def private_hr_page(request: Request):
    if not _user(request):
        return RedirectResponse("/login", status_code=302)
    return FileResponse(STATIC / "index.html")


@app.get("/login")
def login_page(request: Request):
    if _user(request):
        return RedirectResponse("/hr", status_code=302)
    return FileResponse(STATIC / "login.html")


@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    if username == settings.username and password == settings.password:
        request.session["user"] = username
        return RedirectResponse("/hr", status_code=302)
    return RedirectResponse("/login?e=1", status_code=302)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=302)


# --------------------------------------------------------------------------- #
# API кадровика (требует вход)
# --------------------------------------------------------------------------- #
async def _analyze_upload(file: UploadFile, day_type: str) -> dict:
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Пустой файл")
    try:
        rows = load_rows(file.filename or "", data)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Не удалось прочитать файл: {exc}")
    if not rows:
        raise HTTPException(status_code=400, detail="В файле нет строк")
    try:
        result = analyze(rows, day_type)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Ошибка обработки: {exc}")

    result["meta"]["source_filename"] = file.filename
    return result


def _hr_report(result: dict) -> dict:
    rows = []
    for source in result.get("rows", []):
        row = dict(source)
        for key in ("t_in", "t_out"):
            exact = row.pop(f"{key}_exact", "")
            # An older stored report may not contain the original seconds.
            if exact:
                row[key] = exact
        leave = row.get("can_leave", "")
        if re.fullmatch(r"\d{1,2}:\d{2}", leave or ""):
            row["can_leave"] = f"{leave}:00"
        rows.append(row)
    return {"meta": result.get("meta", {}), "rows": rows}


def _employee_clock(value: str) -> str:
    """Never expose seconds, even if the cached report predates minute display."""
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", value or "")
    if not match:
        return ""
    return f"{int(match[1]):02d}:{match[2]}"


def _stored_payload(result: dict, file: UploadFile, request: Request) -> dict:
    return {
        "meta": result["meta"],
        "rows": result["rows"],
        "published_at": dt.datetime.now().strftime("%d.%m.%Y %H:%M"),
        "revision": uuid4().hex,
        "filename": file.filename,
        "by": _user(request),
    }


@app.post("/api/process")
async def api_process(
    request: Request,
    file: UploadFile = File(...),
    day_type: str = Form("auto"),
):
    _require(request)
    result = await _analyze_upload(file, day_type)
    set_latest(_stored_payload(result, file, request))
    return JSONResponse(_hr_report(result))


@app.post("/api/private/process")
async def api_private_process(
    request: Request,
    file: UploadFile = File(...),
    day_type: str = Form("auto"),
):
    _require(request)
    result = await _analyze_upload(file, day_type)
    set_private_latest(_stored_payload(result, file, request))
    return JSONResponse(_hr_report(result))


@app.post("/api/export")
def api_export(request: Request, payload: dict = Body(...)):
    _require(request)
    if not payload.get("rows"):
        raise HTTPException(status_code=400, detail="Нет данных для выгрузки")
    xlsx = build_xlsx(payload)
    fname = "kadry_prisutstvie.xlsx"
    return StreamingResponse(
        io.BytesIO(xlsx),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/latest")
def api_latest(request: Request):
    """Последняя обработанная таблица — чтобы страница кадров не теряла её
    при переходах и перезагрузке."""
    _require(request)
    latest = get_latest()
    if not latest:
        raise HTTPException(status_code=404, detail="Нет обработанных данных")
    return _hr_report(latest)


@app.get("/api/private/latest")
def api_private_latest(request: Request):
    _require(request)
    latest = get_private_latest()
    if not latest:
        raise HTTPException(status_code=404, detail="Нет обработанных данных")
    return _hr_report(latest)


@app.post("/api/clear")
def api_clear(request: Request):
    _require(request)
    store_clear()
    return {"ok": True}


@app.post("/api/private/clear")
def api_private_clear(request: Request):
    _require(request)
    clear_private()
    return {"ok": True}


# --------------------------------------------------------------------------- #
# Публичное API для сотрудников
# --------------------------------------------------------------------------- #
def _report_status_payload(latest: dict | None) -> dict:
    if not latest:
        return {"has_data": False}
    m = latest.get("meta", {})
    report_date = m.get("date")
    return {
        "has_data": True,
        "date": report_date,
        "weekday_name": m.get("weekday_name"),
        "day_type_label": m.get("day_type_label"),
        "required_presence": m.get("required_presence"),
        "required_net": m.get("required_net"),
        "early_required_net": m.get("early_required_net"),
        "early_arrival_cutoff": _employee_clock(m.get("early_arrival_cutoff")),
        "lunch": m.get("lunch"),
        "arrival_window": m.get("arrival_window"),
        "report_is_today": report_date == dt.date.today().isoformat() if report_date else m.get("report_is_today"),
        "published_at": latest.get("published_at"),
        "revision": latest.get("revision"),
        "filename": latest.get("filename"),
        "count": m.get("counts", {}).get("total"),
    }


def _status_payload() -> dict:
    return _report_status_payload(get_latest())


@app.get("/api/status")
def api_status():
    return _status_payload()


@app.get("/api/private/status")
def api_private_status(request: Request):
    _require(request)
    return _report_status_payload(get_private_latest())


@app.get("/api/lookup")
def api_lookup(q: str = ""):
    q = (q or "").strip().lower()
    if len(q) < 3:
        raise HTTPException(status_code=400, detail="Введите минимум 3 символа (фамилию или табельный номер)")
    latest = get_latest()
    if not latest:
        raise HTTPException(status_code=404, detail="Данные ещё не загружены. Загляните позже.")

    matches = []
    for r in latest.get("rows", []):
        if q in r.get("name", "").lower() or q in r.get("tab", "").lower():
            matches.append(
                {
                    "name": r.get("name", ""),
                    "tab": r.get("tab", ""),
                    "t_in": _employee_clock(r.get("t_in", "")),
                    "t_out": _employee_clock(r.get("t_out", "")),
                    "can_leave": _employee_clock(r.get("can_leave", "")),
                    "actual_presence": r.get("actual_presence", ""),
                    "required_net": r.get("required_net", ""),
                    "status": r.get("status", ""),
                    "reason": r.get("reason", ""),
                    "late": r.get("late", False),
                }
            )
    matches.sort(key=lambda x: x["name"])
    return {
        "matches": matches[:30],
        "truncated": len(matches) > 30,
        "status": _report_status_payload(latest),
    }


def _employee_key(value: object) -> str:
    """Preserve text IDs while accepting Excel's numeric ``123.0`` form."""
    text = str(value or "").strip()
    if re.fullmatch(r"\d+(?:\.0+)?", text):
        return str(int(text.split(".", 1)[0]))
    return text.casefold()


def _full_name_key(value: object) -> str:
    return " ".join(str(value or "").casefold().replace("ё", "е").split())


def _names_match(report_name: object, ad_name: str) -> bool:
    """Accept a unique surname/name match, including report initials like И.И."""
    report_parts = re.findall(r"[^\W\d_]+", _full_name_key(report_name))
    ad_parts = re.findall(r"[^\W\d_]+", _full_name_key(ad_name))
    if len(report_parts) < 2 or len(ad_parts) < 2:
        return False
    if report_parts[0] != ad_parts[0] or len(ad_parts[1]) < 2:
        return False
    if len(report_parts[1]) == 1:
        # One initial is not enough to distinguish namesakes.
        if len(report_parts) < 3 or len(ad_parts) < 3:
            return False
        if report_parts[1] != ad_parts[1][0]:
            return False
    elif report_parts[1] != ad_parts[1]:
        return False
    if len(report_parts) >= 3 and len(ad_parts) < 3:
        return False
    if len(report_parts) >= 3:
        patronymic = report_parts[2]
        if patronymic != ad_parts[2] and not (len(patronymic) == 1 and patronymic == ad_parts[2][0]):
            return False
    return True


def _find_portal_employee(rows: list[dict], tab: str, full_name: str) -> tuple[str, dict | None]:
    """Match by AD employee ID, then one unambiguous full name; never surname alone."""
    tab_key = _employee_key(tab)
    name_key = _full_name_key(full_name)
    has_full_name = bool(name_key and len(name_key.split()) >= 2)
    if tab_key:
        numbered = [row for row in rows if _employee_key(row.get("tab")) == tab_key]
        if len(numbered) > 1:
            return "ambiguous", None
        if len(numbered) == 1:
            if not has_full_name or _names_match(numbered[0].get("name"), full_name):
                return "ok", numbered[0]
            # The AD attribute may not be the pass-system number. Never display
            # another employee's times when the exact full names conflict.
    if has_full_name:
        # Initials alone cannot prove identity without the employee ID: both
        # Иван and Игорь may appear as "Иванов И.И." in a daily report.
        matches = [row for row in rows if _full_name_key(row.get("name")) == name_key]
    elif tab_key:
        return "not_found", None
    else:
        return "identity_missing", None
    if not matches:
        return ("identity_mismatch" if tab_key and numbered else "not_found"), None
    if len(matches) != 1:
        return "ambiguous", None
    return "ok", matches[0]


@app.post("/api/portal/me")
def api_portal_me(request: Request, identity: dict = Body(...)):
    """Minimal attendance response for the authenticated portal backend."""
    secret = settings.portal_shared_secret
    if len(secret) < 32 or secret.startswith("CHANGE_ME"):
        raise HTTPException(status_code=503, detail="Связь с порталом не настроена")
    supplied = request.headers.get("X-Kadry-Portal-Token", "")
    if not hmac.compare_digest(supplied, secret):
        raise HTTPException(status_code=403, detail="Доступ запрещён")

    tab = identity.get("tab")
    full_name = identity.get("full_name")
    if not isinstance(tab, str) or not isinstance(full_name, str) or len(tab) > 100 or len(full_name) > 200:
        raise HTTPException(status_code=400, detail="Некорректные данные сотрудника")

    latest = get_latest()
    if not latest:
        return {"state": "no_report"}
    report_date = latest.get("meta", {}).get("date")
    if not report_date:
        return {"state": "undated_report"}
    if report_date != dt.date.today().isoformat():
        return {"state": "stale_report", "report_date": report_date}

    state, employee = _find_portal_employee(latest.get("rows", []), tab, full_name)
    if state != "ok":
        return {"state": state}
    if not employee.get("t_in"):
        return {"state": "no_mark"}
    return {
        "state": "ok",
        "report_date": report_date,
        "t_in": _employee_clock(employee.get("t_in", "")),
        "t_out": _employee_clock(employee.get("t_out", "")),
        "can_leave": _employee_clock(employee.get("can_leave", "")),
        "status": employee.get("status", ""),
    }


@app.exception_handler(HTTPException)
async def _http_exc(request: Request, exc: HTTPException):
    if exc.status_code == 401 and not request.url.path.startswith("/api/"):
        return RedirectResponse("/login", status_code=302)
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
