"""Identity matching and daily freshness for the portal attendance widget."""
import datetime as dt
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from app import main


class PortalAttendanceTests(unittest.TestCase):
    def test_exact_employee_number_wins_over_name(self):
        rows = [
            {"tab": "001.0", "name": "Иванов Иван", "t_in": "8:00"},
            {"tab": "002", "name": "Иванов Иван", "t_in": "8:30"},
        ]
        state, row = main._find_portal_employee(rows, "1", "Иванов Иван")
        self.assertEqual(state, "ok")
        self.assertEqual(row["t_in"], "8:00")

    def test_name_must_be_complete_and_unique(self):
        rows = [
            {"tab": "001", "name": "Семёнов Иван Петрович"},
            {"tab": "002", "name": "Семенов Иван Сергеевич"},
        ]
        self.assertEqual(main._find_portal_employee(rows, "", "Семенов")[0], "identity_missing")
        self.assertEqual(
            main._find_portal_employee(rows, "", "СЕМЕНОВ ИВАН ПЕТРОВИЧ")[0], "ok"
        )
        self.assertEqual(main._find_portal_employee(rows, "", "Иванов Иван")[0], "not_found")
        rows.append({"tab": "003", "name": "Семёнов Иван Петрович"})
        self.assertEqual(main._find_portal_employee(rows, "", "Семенов Иван Петрович")[0], "ambiguous")

    def test_report_initials_require_matching_employee_number(self):
        rows = [{"tab": "001", "name": "Иванов И.И.", "t_in": "8:00"}]
        state, employee = main._find_portal_employee(rows, "001", "Иванов Иван Иванович")
        self.assertEqual(state, "ok")
        self.assertEqual(employee["t_in"], "8:00")
        self.assertEqual(main._find_portal_employee(rows, "", "Иванов Иван Иванович")[0], "not_found")
        rows.append({"tab": "002", "name": "Иванов И.И.", "t_in": "8:30"})
        self.assertEqual(main._find_portal_employee(rows, "001", "Иванов Иван Иванович")[0], "ok")

    def test_conflicting_employee_number_never_shows_another_person(self):
        rows = [
            {"tab": "001", "name": "Иванов Иван", "t_in": "8:00"},
            {"tab": "002", "name": "Петров Петр", "t_in": "8:30"},
        ]
        state, employee = main._find_portal_employee(rows, "001", "Петров Петр")
        self.assertEqual(state, "ok")
        self.assertEqual(employee["name"], "Петров Петр")
        state, employee = main._find_portal_employee(rows, "001", "Сидоров Семен")
        self.assertEqual(state, "identity_mismatch")
        self.assertIsNone(employee)

    def test_shared_secret_is_required(self):
        request = SimpleNamespace(headers={"X-Kadry-Portal-Token": "wrong"})
        with patch.object(main.settings, "portal_shared_secret", "s" * 32):
            with self.assertRaises(HTTPException) as error:
                main.api_portal_me(request, {"tab": "001", "full_name": ""})
        self.assertEqual(error.exception.status_code, 403)

    def test_stale_report_is_rechecked_at_request_time(self):
        yesterday = (dt.date.today() - dt.timedelta(days=1)).isoformat()
        payload = {
            "meta": {"date": yesterday, "report_is_today": True},
            "rows": [{"tab": "001", "name": "Иванов Иван", "t_in": "8:00"}],
        }
        request = SimpleNamespace(headers={"X-Kadry-Portal-Token": "s" * 32})
        with (
            patch.object(main.settings, "portal_shared_secret", "s" * 32),
            patch.object(main, "get_latest", return_value=payload),
        ):
            result = main.api_portal_me(request, {"tab": "001", "full_name": ""})
        self.assertEqual(result, {"state": "stale_report", "report_date": yesterday})

    def test_today_returns_only_requested_employee_times(self):
        payload = {
            "meta": {"date": dt.date.today().isoformat()},
            "rows": [
                {"tab": "001", "name": "Иванов Иван", "t_in": "8:00", "can_leave": "17:02", "status": "onwork"},
                {"tab": "002", "name": "Петров Петр", "t_in": "8:30", "can_leave": "17:32", "status": "onwork"},
            ],
        }
        request = SimpleNamespace(headers={"X-Kadry-Portal-Token": "s" * 32})
        with (
            patch.object(main.settings, "portal_shared_secret", "s" * 32),
            patch.object(main, "get_latest", return_value=payload),
        ):
            result = main.api_portal_me(request, {"tab": "001", "full_name": ""})
        self.assertEqual(result["t_in"], "8:00")
        self.assertEqual(result["can_leave"], "17:02")
        self.assertNotIn("rows", result)
        self.assertNotIn("Петров", str(result))

    def test_employee_without_arrival_mark_has_clear_state(self):
        payload = {
            "meta": {"date": dt.date.today().isoformat()},
            "rows": [{"tab": "001", "name": "Иванов Иван", "t_in": "", "can_leave": ""}],
        }
        request = SimpleNamespace(headers={"X-Kadry-Portal-Token": "s" * 32})
        with (
            patch.object(main.settings, "portal_shared_secret", "s" * 32),
            patch.object(main, "get_latest", return_value=payload),
        ):
            result = main.api_portal_me(request, {"tab": "001", "full_name": "Иванов Иван"})
        self.assertEqual(result, {"state": "no_mark"})


if __name__ == "__main__":
    unittest.main()
