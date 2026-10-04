"""Проверка изоляции двух кадровых страниц на отдельном тестовом сервере.

TEST_BASE=http://127.0.0.1:8164 python3 tests/test_private_http.py
Скрипт изменяет оба отчёта на указанном сервере, поэтому порт 8163 запрещён.
"""
from __future__ import annotations

import http.cookiejar
import io
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


BASE = os.environ.get("TEST_BASE", "").rstrip("/")
if not BASE.startswith("http://127.0.0.1:") or BASE.endswith(":8163"):
    raise SystemExit("Укажите отдельный тестовый сервер: TEST_BASE=http://127.0.0.1:8164")

opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def request(path: str, *, data: bytes | None = None, content_type: str | None = None) -> tuple[int, bytes]:
    req = urllib.request.Request(BASE + path, data=data)
    if content_type:
        req.add_header("Content-Type", content_type)
    try:
        with opener.open(req, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def multipart(filename: str, content: bytes) -> tuple[bytes, str]:
    boundary = "----kadry-private-test"
    body = io.BytesIO()
    body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"day_type\"\r\n\r\nauto\r\n".encode())
    body.write(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
        "Content-Type: application/octet-stream\r\n\r\n".encode()
    )
    body.write(content)
    body.write(f"\r\n--{boundary}--\r\n".encode())
    return body.getvalue(), f"multipart/form-data; boundary={boundary}"


def upload(path: str, filename: str, content: bytes) -> dict:
    body, content_type = multipart(filename, content)
    code, raw = request(path, data=body, content_type=content_type)
    assert code == 200, (path, code, raw[:200])
    return json.loads(raw)


def get_json(path: str) -> tuple[int, dict]:
    code, raw = request(path)
    return code, json.loads(raw)


assert request("/api/private/latest")[0] == 401
assert request("/api/private/status")[0] == 401
assert request("/api/private/clear", data=b"")[0] == 401
unauth_body, unauth_type = multipart("private.csv", b"Tab,Name\n1,Test\n")
assert request("/api/private/process", data=unauth_body, content_type=unauth_type)[0] == 401

form = urllib.parse.urlencode({"username": "demo", "password": "demo"}).encode()
assert request("/login", data=form, content_type="application/x-www-form-urlencoded")[0] == 200
assert request("/hr/private")[0] == 200

public_file = Path("samples/sample.xlsx").read_bytes()
public = upload("/api/process", "sample.xlsx", public_file)
assert public["meta"]["counts"]["total"] == 10

private_file = (
    "Отчёт за 01.09.2026\n"
    "Таб. №,Сотрудник,Подразделение,Должность,Вход,Выход,Присутствие\n"
    "PRIVATE01,Секретный Тестов,Кадры,Тест,08:00,17:20,08:30\n"
    "PRIVATE02,Закрытый Примеров,Кадры,Тест,08:30,17:40,08:25\n"
).encode("utf-8")
private = upload("/api/private/process", "private.csv", private_file)
assert private["meta"]["counts"]["total"] == 2

assert get_json("/api/status")[1]["count"] == 10
assert get_json("/api/private/status")[1]["count"] == 2
assert len(get_json("/api/latest")[1]["rows"]) == 10
assert len(get_json("/api/private/latest")[1]["rows"]) == 2
assert get_json("/api/lookup?q=" + urllib.parse.quote("Секретный"))[1]["matches"] == []
assert get_json("/api/lookup?q=" + urllib.parse.quote("Августинович"))[1]["matches"]

assert request("/api/private/clear", data=b"")[0] == 200
assert get_json("/api/private/status")[1] == {"has_data": False}
assert get_json("/api/status")[1]["count"] == 10

upload("/api/private/process", "private.csv", private_file)
assert request("/api/clear", data=b"")[0] == 200
assert get_json("/api/status")[1] == {"has_data": False}
assert get_json("/api/private/status")[1]["count"] == 2

print("OK: доступ защищён, загрузки и удаление независимы, приватные ФИО не попадают в поиск сотрудников")
