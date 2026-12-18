from datetime import datetime, timedelta, timezone
import io
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import os
import signal

from paper import collect_eurusd as collect
from paper import mac_service as service


class RecoveryTest(TestCase):
    start = datetime(2026, 3, 1, tzinfo=timezone.utc)
    end = datetime(2026, 4, 1, tzinfo=timezone.utc)

    def test_month_falls_back_to_smaller_requests_without_boundary_duplicates(self):
        def reply(folder, login, left, right, symbol):
            if left == self.start and right == self.end:
                raise collect.HistoryUnavailable("timeout")
            return {(left+timedelta(minutes=5*i)).strftime("%Y.%m.%d %H:%M"): {}
                    for i in range((right-left).days*288+1)}
        with patch.object(collect, "request", side_effect=reply), redirect_stdout(io.StringIO()):
            rows = collect.month(None, "1", self.start, self.end, "GBPUSD.sd")
        self.assertEqual(len(rows), 31*288)
        self.assertEqual(max(rows), "2026.03.31 23:55")

    def test_pending_or_account_change_cannot_be_retried(self):
        with patch.object(collect, "request", side_effect=RuntimeError("Conta alterada")) as req:
            with self.assertRaisesRegex(RuntimeError, "Conta alterada"):
                collect.month(None,"1",self.start,self.end,"GBPUSD.sd")
            req.assert_called_once()

    def test_missing_month_continues_and_resumes(self):
        with TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp)), \
             patch("sys.argv", ["collector","--folder",tmp,"--demo","1","--symbol","GBPUSD.sd"]), \
             redirect_stdout(io.StringIO()):
            (Path(tmp)/"DWX_Orders.txt").write_text("{}")
            def reply(folder,login,left,right,symbol):
                if left.month==3:
                    raise collect.HistoryUnavailable("timeout")
                return {str(left):{}}
            with patch.object(collect,"month",side_effect=reply) as fetch:
                with self.assertRaises(SystemExit) as err:
                    collect.main()
                self.assertEqual(err.exception.code,3)
                self.assertEqual(fetch.call_count,12)
            archive=Path(tmp)/"Desktop/Autoxtrade-M5/GBPUSD.sd"
            self.assertFalse((archive/"GBPUSD.sd_M5_anual.txt").exists())
            with patch.object(collect,"month",return_value={"March":{}}) as retry:
                collect.main()
                retry.assert_called_once()
                self.assertEqual(retry.call_args.args[2],self.start)

    def test_match_only_same_user_account_and_manual_command(self):
        def result(s):
            return SimpleNamespace(stdout=s)
        for extra,expected in [("",42),(" --background",None),("2",None)]:
            with patch.object(service.subprocess,"run",side_effect=[
                    result("42"),result("42"),result(f"{os.getuid()} /bin/python -m paper.demo_monitor --demo 1{extra}")]):
                self.assertEqual(service.manual_pid(Path("/tmp"),"1"),expected)

    def test_transfer_rechecks_pid_and_backs_up(self):
        for pid in (42,43):
            with TemporaryDirectory() as tmp,patch.object(service,"manual_pid",side_effect=[42,pid]), \
                    patch.object(service.os,"kill") as kill,redirect_stdout(io.StringIO()):
                root=Path(tmp)/"monitor"
                root.mkdir()
                (root/"painel.json").write_text("original")
                service.transfer(root,"1")
                self.assertEqual(next(Path(tmp).glob("backup-*/painel.json")).read_text(),"original")
                if pid==42:
                    kill.assert_called_once_with(42,signal.SIGINT)
                else:
                    kill.assert_not_called()
