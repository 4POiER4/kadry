"""Проверка бизнес-логики без внешних зависимостей: python3 tests/test_logic.py"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.calc import analyze, fmt, to_minutes  # noqa: E402

HEADER = [
    "Таб. №", "Сотрудник", "Подразделение", "Должность",
    "01.09.2026 Вторник[Вход]", "01.09.2026 Вторник[Выход]",
    "01.09.2026 Вторник[Присутствие]", "Всего",
]
FRI_HEADER = [
    "Таб. №", "Сотрудник", "Подразделение", "Должность",
    "04.09.2026 Пятница[Вход]", "04.09.2026 Пятница[Выход]",
    "04.09.2026 Пятница[Присутствие]", "Всего",
]

TITLE = ["Время прихода, ухода, присутствия за период с 01 сен, 2026 по 01 сен, 2026"]


def row(tab, name, tin, tout, actual=""):
    return [tab, name, "Группа № 1", "Инженер", tin, tout, actual, ""]


passed = failed = 0


def check(label, got, want):
    global passed, failed
    if got == want:
        passed += 1
        print(f"  ok   {label}: {got!r}")
    else:
        failed += 1
        print(f"  FAIL {label}: got {got!r}, want {want!r}")


print("to_minutes:")
check("time 8:26", to_minutes(dt.time(8, 26)), 506)
check("str 17:33", to_minutes("17:33"), 1053)
check("excel frac", to_minutes(0.5), 720)
check("zero -> 0", to_minutes("00:00"), 0)
check("empty -> None", to_minutes(""), None)

print("\nПн–Чт (окно прихода 8:00–8:58, норма присутствия 9:02, зачёт 8:17):")
rows = [
    TITLE, [], HEADER,
    row("001", "Пришёл 8:45, ушёл 17:47 (ровно норма)", dt.time(8, 45), dt.time(17, 47)),
    row("002", "Пришёл 8:00, ушёл 17:10 (9:10 — норма)", dt.time(8, 0), dt.time(17, 10)),
    row("003", "Пришёл 8:30, ушёл 17:00 (8:30 — недоработка)", dt.time(8, 30), dt.time(17, 0)),
    row("004", "Пришёл 9:15 (поздно), отработал 9:30", dt.time(9, 15), dt.time(18, 45)),
    row("005", "Нет отметок", "00:00", "00:00"),
    row("006", "Только вход", dt.time(8, 10), ""),
]
res = analyze(rows, "auto")
m = res["meta"]
check("day_type", m["day_type"], "week")
check("weekday_name", m["weekday_name"], "вторник")
check("required_presence", m["required_presence"], "9:02")
check("required_net", m["required_net"], "8:17")
st = {r["tab"]: r["status"] for r in res["rows"]}
check("001 green", st["001"], "green")
check("002 green", st["002"], "green")
check("003 red", st["003"], "red")
check("004 red (late)", st["004"], "red")
check("005 nodata", st["005"], "nodata")
check("006 red (incomplete, past date)", st["006"], "red")
check("counts", m["counts"], {"total": 6, "green": 2, "red": 3, "onwork": 0, "nodata": 1})
check("номера строк исходного отчёта", [r["row_number"] for r in res["rows"]], list(range(1, 7)))
r001 = next(r for r in res["rows"] if r["tab"] == "001")
check("001 can_leave 8:45+9:02", r001["can_leave"], "17:47")
r002 = next(r for r in res["rows"] if r["tab"] == "002")
check("002 can_leave (ранний приход не ускоряет)", r002["can_leave"], "17:02")
r003 = next(r for r in res["rows"] if r["tab"] == "003")
check("003 net", r003["net"], "7:45")
check("003 delta", r003["delta"], "-0:32")
r004 = next(r for r in res["rows"] if r["tab"] == "004")
check("004 reason has late", "Поздний приход" in r004["reason"], True)
check("004 can_leave от факта (9:15+9:02)", r004["can_leave"], "18:17")

print("\nРанняя норма Пн–Чт применяется только при входе строго раньше 07:59:00:")
early_rows = [
    TITLE, [], HEADER,
    row("401", "Пришёл 07:58:59, выполнил раннюю норму",
        dt.time(7, 58, 59), dt.time(17, 1), "08:16"),
    row("402", "Пришёл ровно 8:00 — обычная норма",
        dt.time(8, 0), dt.time(17, 2), "08:17"),
    row("403", "Пришёл 07:58:59, фактического присутствия не хватает минуту",
        dt.time(7, 58, 59), dt.time(17, 1), "08:15"),
]
eres = analyze(early_rows, "week")
erst = {r["tab"]: r for r in eres["rows"]}
check("401 early flag", erst["401"]["early"], True)
check("401 early required net", erst["401"]["required_net"], "8:16")
check("401 early required presence", erst["401"]["required_presence"], "9:01")
check("401 early can_leave", erst["401"]["can_leave"], "17:01")
check("401 green", erst["401"]["status"], "green")
check("403 red", erst["403"]["status"], "red")
check("403 deficit one minute", "0:01" in erst["403"]["reason"], True)
check("402 at 8:00 is not early", erst["402"]["early"], False)
check("402 regular required net", erst["402"]["required_net"], "8:17")
check("402 regular can_leave", erst["402"]["can_leave"], "17:02")

print("\nФактическое присутствие из столбца G:")
actual_rows = [
    TITLE, [], HEADER,
    row("301", "Интервал достаточный, фактическое присутствие меньше нормы",
        dt.time(7, 49), dt.time(17, 49), "06:52"),
    row("302", "Фактическое присутствие ровно по зачётной норме",
        dt.time(8, 0), dt.time(17, 10), "08:17"),
    row("303", "Явное нулевое присутствие при наличии отметок",
        dt.time(8, 0), dt.time(17, 10), "00:00"),
    row("304", "Некорректное фактическое присутствие",
        dt.time(8, 0), dt.time(17, 10), "ошибка"),
]
ares = analyze(actual_rows, "week")
arst = {r["tab"]: r for r in ares["rows"]}
check("301 actual presence displayed", arst["301"]["actual_presence"], "6:52")
check("301 red by actual presence", arst["301"]["status"], "red")
check("301 actual deficit reason", "Фактическое присутствие" in arst["301"]["reason"], True)
check("301 net still uses interval minus lunch", arst["301"]["net"], "9:15")
check("301 interval delta uses early norm", arst["301"]["delta"], "+0:59")
check("302 green", arst["302"]["status"], "green")
check("303 zero actual presence displayed", arst["303"]["actual_presence"], "0:00")
check("303 red by zero actual presence", arst["303"]["status"], "red")
check("304 invalid actual presence is red", arst["304"]["status"], "red")

print("\nУтренний файл за сегодня: пришёл, выхода ещё нет -> «на работе» (или «нарушение», если поздно):")
today = dt.date.today()
th = [
    "Таб. №", "Сотрудник", "Подразделение", "Должность",
    f"{today.strftime('%d.%m.%Y')} [Вход]", f"{today.strftime('%d.%m.%Y')} [Выход]",
    "[Присутствие]", "Всего",
]
trows = [
    TITLE, [], th,
    row("201", "Пришёл 8:30, ещё на работе", dt.time(8, 30), "00:00"),
    row("202", "Пришёл 9:20 поздно, ещё на работе", dt.time(9, 20), ""),
]
tres = analyze(trows, "week")
tst = {r["tab"]: r for r in tres["rows"]}
check("201 onwork (вовремя)", tst["201"]["status"], "onwork")
check("201 can_leave 8:30+9:02", tst["201"]["can_leave"], "17:32")
check("202 red (опоздал, ещё на работе -> нарушение)", tst["202"]["status"], "red")
check("202 late flag", tst["202"]["late"], True)
check("202 reason", tst["202"]["reason"], "Поздний приход (9:20 позже 8:58)")
check("202 can_leave от факта 9:20+9:02", tst["202"]["can_leave"], "18:22")
check("onwork в counts", tres["meta"]["counts"]["onwork"], 1)
check("red в counts (опоздавший на работе)", tres["meta"]["counts"]["red"], 1)

print("\nПятница (окно прихода 8:00–8:58, норма присутствия 7:47, зачёт 7:02):")
frows = [
    TITLE, [], FRI_HEADER,
    row("101", "Пришёл 8:45, ушёл 17:00 (запас над нормой)", dt.time(8, 45), dt.time(17, 0)),
    row("102", "Пришёл 8:00, ушёл 15:30 (7:30 — недоработка)", dt.time(8, 0), dt.time(15, 30)),
]
fres = analyze(frows, "auto")
check("day_type fri", fres["meta"]["day_type"], "fri")
check("required_presence fri", fres["meta"]["required_presence"], "7:47")
check("required_net fri", fres["meta"]["required_net"], "7:02")
fst = {r["tab"]: r["status"] for r in fres["rows"]}
check("101 green", fst["101"], "green")
check("102 red", fst["102"], "red")
r101 = next(r for r in fres["rows"] if r["tab"] == "101")
check("101 can_leave 8:45+7:47 (пятница)", r101["can_leave"], "16:32")

fri_early_rows = [
    TITLE, [], FRI_HEADER,
    row("104", "Пятница, пришёл 07:58:59", dt.time(7, 58, 59), dt.time(15, 46), "07:01"),
]
fri_early = analyze(fri_early_rows, "auto")["rows"][0]
check("104 Friday early required net", fri_early["required_net"], "7:01")
check("104 Friday early required presence", fri_early["required_presence"], "7:46")
check("104 Friday early can_leave", fri_early["can_leave"], "15:46")
check("104 Friday early green", fri_early["status"], "green")

print("\nСекунды и граница раннего прихода:")
for arrival, shown_arrival, early, week_leave, fri_leave in [
    ("07:58:10", "07:58", True, "17:01", "15:46"),
    ("07:58:59", "07:58", True, "17:01", "15:46"),
    ("07:59:00", "07:59", False, "17:02", "15:47"),
    ("07:59:18", "07:59", False, "17:02", "15:47"),
    ("07:59:59", "07:59", False, "17:02", "15:47"),
    ("08:00:00", "08:00", False, "17:02", "15:47"),
    ("08:00:18", "08:01", False, "17:03", "15:48"),
    ("08:10:15", "08:11", False, "17:13", "15:58"),
    ("09:00:18", "09:01", False, "18:03", "16:48"),
]:
    for mode, leave, early_net, regular_net in [
        ("week", week_leave, "8:16", "8:17"),
        ("fri", fri_leave, "7:01", "7:02"),
    ]:
        result = analyze([TITLE, [], HEADER, row("510", "Секундная отметка", arrival, "")], mode)
        record = result["rows"][0]
        check(f"{mode} {arrival} ранняя норма и уход",
              (record["t_in"], record["early"], record["required_net"], record["can_leave"]),
              (shown_arrival, early, early_net if early else regular_net, leave))

for arrival in (dt.time(8, 10, 15), dt.datetime(2026, 12, 14, 8, 10, 15), (8 * 3600 + 10 * 60 + 15) / 86400):
    result = analyze([TITLE, [], HEADER, row("511", "Секундная отметка", arrival, "")], "week")
    check(f"{type(arrival).__name__}: округление входа вверх",
          (result["rows"][0]["t_in"], result["rows"][0]["can_leave"]), ("08:11", "17:13"))

print("\nПубличное время по минутам, фактические отметки для кадров:")
precise = analyze([TITLE, [], HEADER, row("999", "Тестовый сотрудник", "08:10:15", "17:14:23")], "week")["rows"][0]
check("отображение для сотрудников",
      (precise["t_in"], precise["t_out"], precise["can_leave"]),
      ("08:11", "17:14", "17:13"))
check("точные отметки для кадров", (precise["t_in_exact"], precise["t_out_exact"]),
      ("08:10:15", "17:14:23"))

print("\nСтатистика прихода: включительные границы и пропущенные отметки:")
arrival_rows = [
    TITLE, [], HEADER,
    row("501", "Пришёл в 7:59", dt.time(7, 59), ""),
    row("502", "Пришёл в 8:00", dt.time(8, 0), ""),
    row("503", "Пришёл в 8:30", dt.time(8, 30), ""),
    row("504", "Пришёл в 8:31", dt.time(8, 31), ""),
    row("505", "Пришёл в 8:59", dt.time(8, 59), ""),
    row("506", "Пришёл в 9:00", dt.time(9, 0), ""),
    row("507", "Нет входа", "00:00", "00:00"),
]
arrival_result = analyze(arrival_rows, "week")
check("группы прихода", arrival_result["meta"]["arrival_counts"], {
    "through_0759": 1,
    "from_0800_to_0830": 2,
    "from_0831_to_0859": 2,
})
check("номер закреплён за записью", [r["row_number"] for r in arrival_result["rows"]], list(range(1, 8)))

samus_rows = [
    TITLE, [], FRI_HEADER,
    row("0000022044", "Самусь Елена Ивановна, пришла 8:21", dt.time(8, 21), "00:00"),
]
samus = analyze(samus_rows, "auto")["rows"][0]
check("Самусь can_leave 8:21+7:47 (пятница)", samus["can_leave"], "16:08")

print("\nРучной выбор дня перекрывает авто:")
mres = analyze(rows, "fri")
check("forced fri", mres["meta"]["day_type"], "fri")
check("source manual", mres["meta"]["day_type_source"], "manual")

print("\nПозиционный фолбэк (без заголовков):")
pos_rows = [
    ["001", "Иванов И.И.", "Отдел", "Инженер", dt.time(8, 40), dt.time(17, 50)],
]
pres = analyze(pos_rows, "week")
check("header_found False", pres["meta"]["header_found"], False)
check("row parsed green", pres["rows"][0]["status"], "green")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
