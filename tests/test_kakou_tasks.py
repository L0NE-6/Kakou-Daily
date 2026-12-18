import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("kakou_daily_tasks", ROOT / "kakou_daily.py")
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class FakeTaskClient:
    def __init__(self, newbie_before=None, newbie_after=None, welfare_before=None, welfare_after=None):
        self.newbie_before = newbie_before or {"tasks": []}
        self.newbie_after = newbie_after or self.newbie_before
        self.welfare_before = welfare_before or {"enabled": True, "items": []}
        self.welfare_after = welfare_after or self.welfare_before
        self.calls = []
        self.newbie_reads = 0
        self.welfare_reads = 0

    def checkin_reward(self, account):
        self.calls.append(("GET", "/client/checkin/reward"))
        return 200, {"code": 0, "data": {
            "checked_in_today": True,
            "device_claimed_today": True,
            "amount": "0.15",
            "newbie_unified": False,
            "tasks": [{"key": "newbie_checkin", "title": "连续签到", "status": "claimable"}],
        }}

    def newbie_gift(self, account):
        self.calls.append(("GET", "/user/newbie-gift-pack"))
        self.newbie_reads += 1
        return 200, {"code": 0, "data": self.newbie_before if self.newbie_reads == 1 else self.newbie_after}

    def claim_newbie_task(self, account, key):
        self.calls.append(("POST", "/user/newbie-gift-pack/tasks/%s/claim" % key))
        return 200, {"code": 0, "message": "success"}

    def welfare(self, account):
        self.calls.append(("GET", "/welfare"))
        self.welfare_reads += 1
        return 200, {"code": 0, "data": self.welfare_before if self.welfare_reads == 1 else self.welfare_after}

    def claim_welfare(self, account, item_id):
        self.calls.append(("POST", "/welfare/%s/claim" % item_id))
        return 200, {"code": 0, "message": "success"}


class KakouTaskCenterTests(unittest.TestCase):
    def account(self):
        return MODULE.Account("主号", "jwt-token")

    def test_claims_newbie_and_welfare_tasks_and_confirms(self):
        client = FakeTaskClient(
            newbie_before={"tasks": [
                {"key": "newbie_checkin", "title": "连续签到", "status": "claimable"},
                {"key": "first_api_activation", "title": "首次调用", "status": "incomplete"},
                {"key": "first_balance_recharge", "title": "充值", "status": "claimed"},
            ]},
            newbie_after={"tasks": [
                {"key": "newbie_checkin", "title": "连续签到", "status": "claimed"},
                {"key": "first_api_activation", "title": "首次调用", "status": "incomplete"},
                {"key": "first_balance_recharge", "title": "充值", "status": "claimed"},
            ]},
            welfare_before={"enabled": True, "items": [
                {"id": 1, "state": "unclaimed", "threshold": "10"},
                {"id": 2, "state": "claimed", "threshold": "20"},
                {"id": 3, "state": "unclaimed", "threshold": "30", "super_plan_id": 9, "super_available": False},
            ]},
            welfare_after={"enabled": True, "items": [
                {"id": 1, "state": "claimed", "threshold": "10"},
                {"id": 2, "state": "claimed", "threshold": "20"},
                {"id": 3, "state": "unclaimed", "threshold": "30", "super_plan_id": 9, "super_available": False},
            ]},
        )
        summary = MODULE.run_task_center(self.account(), client)
        self.assertTrue(summary["ok"])
        self.assertEqual(2, summary["claimed"])
        self.assertEqual(["newbie_checkin"], summary["newbie"]["claimed"])
        self.assertEqual(["newbie_checkin"], summary["newbie"]["confirmed"])
        self.assertEqual(["1"], summary["welfare"]["claimed"])
        self.assertEqual(["1"], summary["welfare"]["confirmed"])
        self.assertIn(("POST", "/user/newbie-gift-pack/tasks/newbie_checkin/claim"), client.calls)
        self.assertIn(("POST", "/welfare/1/claim"), client.calls)
        self.assertNotIn(("POST", "/welfare/3/claim"), client.calls)
        self.assertEqual([{"key": "newbie_checkin", "title": "连续签到", "status": "claimable"}], summary["checkin_reward"]["tasks"])

    def test_auth_error_in_panel_marks_failure(self):
        class AuthClient(FakeTaskClient):
            def checkin_reward(self, account):
                return 401, {"code": "AUTH", "message": "expired"}

        summary = MODULE.run_task_center(self.account(), AuthClient())
        self.assertFalse(summary["ok"])
        self.assertTrue(any("登录态已失效" in item for item in summary["errors"]))

    def test_claim_failure_is_collected(self):
        class FailClient(FakeTaskClient):
            def claim_newbie_task(self, account, key):
                return 200, {"code": "TASK_NOT_READY", "message": "任务未完成"}

        client = FailClient(
            newbie_before={"tasks": [{"key": "newbie_checkin", "title": "签到", "status": "claimable"}]},
        )
        summary = MODULE.run_task_center(self.account(), client)
        self.assertEqual([], summary["newbie"]["claimed"])
        self.assertEqual("TASK_NOT_READY", summary["newbie"]["failed"][0]["code"])


if __name__ == "__main__":
    unittest.main()
