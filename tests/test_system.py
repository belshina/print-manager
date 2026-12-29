"""Einbindung ins System (M8): Aktualisieren aus der Oberfläche, Pull Requests auflisten, Autostart, App-Fenster."""

import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

TMP = tempfile.mkdtemp(prefix="pm-system-")
for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data"),
                 ("XDG_STATE_HOME", "state")):
    os.environ[var] = os.path.join(TMP, sub)

from print_manager import system  # noqa: E402
from print_manager.config import Config  # noqa: E402
from print_manager.server import AppState, create_server  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")


def git(*args, cwd):
    res = subprocess.run(["git"] + list(args), cwd=str(cwd), env=dict(os.environ, **GIT_ENV),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    if res.returncode != 0:
        raise AssertionError("git %s: %s" % (" ".join(args), res.stdout))
    return res.stdout.strip()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_remote(base: Path):
    """Bare-Remote mit dem aktuellen Stand des Repos (auch nicht committete Dateien) als ``main``."""
    work = base / "arbeit"
    work.mkdir(parents=True)
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=str(REPO),
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if listed.returncode == 0:
        files = listed.stdout.decode().split("\0")
    else:  # kein Klon, z. B. von test.sh per git archive entpackt
        files = [str(p.relative_to(REPO)) for p in REPO.rglob("*")
                 if p.is_file() and "__pycache__" not in p.parts and ".print-manager" not in p.parts]
    for rel in filter(None, files):
        src = REPO / rel
        if src.is_file():
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src), str(work / rel))
    git("init", "-q", "-b", "main", cwd=work)
    git("add", ".", cwd=work)
    git("commit", "-qm", "Ausgangsstand", cwd=work)
    remote = base / "remote.git"
    git("clone", "-q", "--bare", str(work), str(remote), cwd=base)
    git("remote", "add", "origin", str(remote), cwd=work)
    git("fetch", "-q", "origin", cwd=work)
    return work, remote


def wait_ping(port, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if system.ping(port):
            return True
        time.sleep(0.1)
    return False


def commit_change(work: Path, subject: str, name="NEU.txt"):
    (work / name).write_text(subject + "\n", encoding="utf-8")
    git("add", name, cwd=work)
    git("commit", "-qm", subject, cwd=work)
    return git("rev-parse", "HEAD", cwd=work)


class InstallInfoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir=TMP))
        self.app = self.tmp / "app"
        self.app.mkdir()
        self.src = self.tmp / "quelle"
        self.src.mkdir()
        for name in ("update.sh", "test.sh", "install.sh"):
            (self.src / name).write_text("#!/bin/sh\n")
        (self.src / ".git").mkdir()

    def write(self, data):
        (self.app / "install.json").write_text(json.dumps(data) if not isinstance(data, str) else data)

    def test_missing_file(self):
        self.assertIn("Quellordner gestartet", system.install_info(self.app)["error"])

    def test_valid(self):
        self.write({"source": str(self.src), "commit": "a" * 40, "launcher": "/home/k/.local/bin/print-manager",
                    "installed": "2026-12-29 12:00:00"})
        info = system.install_info(self.app)
        self.assertEqual((info["source"], info["commit"]), (str(self.src), "a" * 40))

    def test_invalid(self):
        for data, part in (("{kaputt", "nicht lesbar"), ([1, 2], "nicht lesbar"), ({"source": "relativ"}, "Quellordner"),
                           ({"source": str(self.tmp / "fehlt")}, "unvollständig")):
            self.write(data)
            self.assertIn(part, system.install_info(self.app)["error"])
        self.write({"source": str(self.src), "commit": "kein-hash", "launcher": "relativ"})
        info = system.install_info(self.app)
        self.assertEqual((info["commit"], info["launcher"]), ("", ""))

    def test_zip_download(self):
        (self.src / ".git").rmdir()
        self.write({"source": str(self.src)})
        self.assertIn("ZIP-Download", system.install_info(self.app)["error"])

    def test_testversion(self):
        self.write({"source": str(self.src)})
        with mock.patch.dict(os.environ, {"PRINT_MANAGER_TESTVERSION": "PR #7: Probe"}):
            self.assertIn("Testversion", system.install_info(self.app)["error"])
            self.assertEqual(system.testversion(), "PR #7: Probe")


class UpdateCheckTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(dir=TMP))
        self.work, self.remote = make_remote(self.base)
        self.src = self.base / "quelle"
        git("clone", "-q", str(self.remote), str(self.src), cwd=self.base)
        self.installed = git("rev-parse", "HEAD", cwd=self.src)

    def test_up_to_date_and_new_commits(self):
        info = {"source": str(self.src), "commit": self.installed}
        status = system.check_updates(info)
        self.assertEqual((status["available"], status["error"]), (False, None))
        commit_change(self.work, "Erste Neuerung")
        commit_change(self.work, "Zweite Neuerung", "NEU2.txt")
        git("push", "-q", "origin", "main", cwd=self.work)
        status = system.check_updates(info)
        self.assertTrue(status["available"])
        self.assertEqual([c["subject"] for c in status["changes"]], ["Zweite Neuerung", "Erste Neuerung"])
        # Prüfen ändert den Quellordner nicht (nur origin/main)
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.src), self.installed)

    def test_unknown_commit(self):
        status = system.check_updates({"source": str(self.src), "commit": ""})
        self.assertTrue(status["available"] and status["unknown"])

    def test_unreachable(self):
        git("remote", "set-url", "origin", str(self.base / "gibt-es-nicht"), cwd=self.src)
        status = system.check_updates({"source": str(self.src), "commit": self.installed})
        self.assertFalse(status["available"])
        self.assertIn("GitHub nicht erreichbar", status["error"])

    def test_background(self):
        updates = system.Updates()
        info = {"source": str(self.src), "commit": self.installed}
        self.assertTrue(updates.get(info)["checking"])
        for _ in range(100):
            if not updates.get(info)["checking"]:
                break
            time.sleep(0.05)
        self.assertEqual(updates.get(info)["available"], False)


class ScriptTests(unittest.TestCase):
    """update.sh --neustart und test.sh --liste mit einem lokalen Remote statt GitHub."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(dir=TMP))
        self.work, self.remote = make_remote(self.base)
        self.home = self.base / "home"
        self.home.mkdir()
        self.src = self.home / "werkzeuge" / "print-manager"
        git("clone", "-q", str(self.remote), str(self.src), cwd=self.base)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_") and k != "PYTHONPATH"}
        self.env.update(GIT_ENV, HOME=str(self.home))

    def run_cmd(self, *cmd, timeout=120):
        return subprocess.run([str(c) for c in cmd], cwd=str(self.src), env=self.env, timeout=timeout,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True)

    def install_json(self):
        path = self.home / ".local" / "share" / "print-manager" / "app" / "install.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def test_update_with_restart(self):
        res = self.run_cmd(self.src / "install.sh")
        self.assertEqual(res.returncode, 0, res.stdout)
        before = self.install_json()
        self.assertEqual(before["source"], str(self.src))
        self.assertEqual(before["commit"], git("rev-parse", "HEAD", cwd=self.src))
        new = commit_change(self.work, "Neue Funktion")
        git("push", "-q", "origin", "main", cwd=self.work)

        port = free_port()
        dummy = subprocess.Popen(["sleep", "1"])  # steht für den laufenden Print Manager
        threading.Thread(target=dummy.wait, daemon=True).start()  # sonst bliebe er als Zombie „am Leben“
        res = self.run_cmd(self.src / "update.sh", "--neustart", dummy.pid, port)
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("Neue Funktion", res.stdout)
        self.assertIn("Ergebnis: ok", res.stdout)
        self.assertEqual(self.install_json()["commit"], new)
        try:
            self.assertTrue(wait_ping(port), "Print Manager wurde nicht neu gestartet")
        finally:
            launcher = self.home / ".local" / "bin" / "print-manager"
            res = self.run_cmd(launcher, "--quit", "--port", port)
            self.assertIn("beendet", res.stdout)
        for _ in range(50):
            if not system.ping(port):
                break
            time.sleep(0.1)
        self.assertFalse(system.ping(port))
        log = self.home / ".local" / "state" / "print-manager" / "print-manager.log"
        self.assertIn("läuft auf", log.read_text(encoding="utf-8"))

    def test_update_fails_without_damage(self):
        self.run_cmd(self.src / "install.sh")
        (self.src / "README.md").write_text("lokal geändert\n")  # git switch/pull scheitert nicht daran,
        git("remote", "set-url", "origin", str(self.base / "weg"), cwd=self.src)  # aber am fehlenden Remote
        port = free_port()
        res = self.run_cmd(self.src / "update.sh", "--neustart", 999999, port)
        self.assertIn("Ergebnis: fehler", res.stdout)
        self.assertIn("nichts installiert", res.stdout)
        # Die bisherige Version startet trotzdem wieder
        launcher = self.home / ".local" / "bin" / "print-manager"
        try:
            self.assertTrue(wait_ping(port), "bisherige Version wurde nicht wieder gestartet")
        finally:
            self.run_cmd(launcher, "--quit", "--port", port)

    def test_zombie_counts_as_ended(self):
        self.run_cmd(self.src / "install.sh")
        dummy = subprocess.Popen(["true"])  # wird nicht abgeholt: Zombie
        time.sleep(0.3)
        port = free_port()
        res = self.run_cmd(self.src / "update.sh", "--neustart", dummy.pid, port, timeout=60)
        dummy.wait()
        self.assertIn("Ergebnis: ok", res.stdout)
        try:
            self.assertTrue(wait_ping(port))
        finally:
            self.run_cmd(self.home / ".local" / "bin" / "print-manager", "--quit", "--port", port)

    def test_bad_arguments(self):
        res = self.run_cmd(self.src / "update.sh", "--neustart", "1;rm", "8765")
        self.assertEqual(res.returncode, 2)

    def test_list_prs(self):
        sha = commit_change(self.work, "Offener Vorschlag")
        git("push", "-q", "origin", "HEAD:refs/heads/claude/vorschlag", cwd=self.work)
        git("update-ref", "refs/pull/3/head", sha, cwd=self.remote)
        # Gemergter PR und PR ohne eigenen Branch (Fork) erscheinen nicht
        git("update-ref", "refs/pull/1/head", git("rev-parse", "main", cwd=self.remote), cwd=self.remote)
        git("update-ref", "refs/heads/alt", git("rev-parse", "main", cwd=self.remote), cwd=self.remote)
        fork = commit_change(self.work, "Fremder Vorschlag", "FORK.txt")
        git("push", "-q", "origin", "HEAD:refs/pull/4/head", cwd=self.work)
        self.assertTrue(fork)
        res = self.run_cmd(self.src / "test.sh", "--liste")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertEqual(res.stdout.strip().splitlines(), ["3\tOffener Vorschlag"])
        listed = system.list_prs({"source": str(self.src)})
        self.assertEqual(listed, {"prs": [{"number": 3, "title": "Offener Vorschlag"}], "error": None})


class AutostartTests(unittest.TestCase):
    def setUp(self):
        self.cfg = Path(tempfile.mkdtemp(dir=TMP))
        patcher = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.cfg)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_on_off(self):
        self.assertFalse(system.autostart_enabled())
        self.assertTrue(system.set_autostart(True, "/home/k ing/.local/bin/print-manager"))
        text = (self.cfg / "autostart" / "print-manager.desktop").read_text()
        self.assertIn('Exec="/home/k ing/.local/bin/print-manager" --no-browser', text)
        self.assertFalse(system.set_autostart(False, ""))
        self.assertFalse(system.set_autostart(False, ""))  # zweimal aus schadet nicht
        with self.assertRaises(ValueError):
            system.set_autostart(True, "relativ")

    def test_quote(self):
        self.assertEqual(system.desktop_quote("/usr/bin/pm"), "/usr/bin/pm")
        self.assertEqual(system.desktop_quote('/a "b"/$x'), '"/a \\"b\\"/\\$x"')
        self.assertEqual(system.desktop_quote("/a%b"), '"/a%%b"')


class AppWindowTests(unittest.TestCase):
    def test_flatpak_browser(self):
        tmp = Path(tempfile.mkdtemp(dir=TMP))
        bindir = tmp / "bin"
        bindir.mkdir()
        (bindir / "flatpak").write_text("#!/bin/sh\n")
        (bindir / "flatpak").chmod(0o755)
        apps = tmp / "flatpak"
        with mock.patch.dict(os.environ, {"PATH": str(bindir)}):
            self.assertIsNone(system.app_window_command("http://127.0.0.1:8765/", [apps]))
            (apps / "app" / "com.brave.Browser" / "current").mkdir(parents=True)
            cmd = system.app_window_command("http://127.0.0.1:8765/", [apps])
        self.assertEqual(cmd, [str(bindir / "flatpak"), "run", "com.brave.Browser",
                               "--app=http://127.0.0.1:8765/", "--class=Print Manager"])

    def test_native_first(self):
        tmp = Path(tempfile.mkdtemp(dir=TMP))
        for name in ("flatpak", "chromium"):
            (tmp / name).write_text("#!/bin/sh\n")
            (tmp / name).chmod(0o755)
        (tmp / "fp" / "app" / "org.chromium.Chromium" / "current").mkdir(parents=True)
        with mock.patch.dict(os.environ, {"PATH": str(tmp)}):
            cmd = system.app_window_command("http://x/", [tmp / "fp"])
        self.assertEqual(cmd[0], str(tmp / "chromium"))


class TestRunnerTests(unittest.TestCase):
    def test_start_validates_number(self):
        tests = system.Tests()
        info = {"source": TMP}
        for bad in (None, "3", 0, -1, True, 3.5):
            with self.assertRaises(ValueError):
                tests.start(info, bad, popen=mock.Mock())

    def test_start_command(self):
        tests = system.Tests()
        popen = mock.Mock()
        popen.return_value.poll.return_value = None
        with mock.patch.object(system, "ping", return_value=None):
            tests.start({"source": "/q"}, 12, popen=popen)
            self.assertTrue(tests.running())
            with self.assertRaises(ValueError):
                tests.start({"source": "/q"}, 13, popen=popen)
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["/q/test.sh", "12"])
        self.assertEqual(kwargs["env"]["PRINT_MANAGER_AUS_OBERFLAECHE"], "1")
        self.assertTrue(kwargs["start_new_session"])
        self.assertNotIn("shell", kwargs)

    def test_update_command(self):
        popen = mock.Mock()
        system.start_update({"source": "/q"}, 4711, 8765, popen=popen)
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["/q/update.sh", "--neustart", "4711", "8765"])
        self.assertTrue(kwargs["start_new_session"])

    def test_last_update(self):
        system.update_log().parent.mkdir(parents=True, exist_ok=True)
        system.update_log().write_text("Neu in dieser Version:\n  - X\nErgebnis: ok\n")
        self.assertTrue(system.last_update()["ok"])
        system.update_log().write_text("Update nicht möglich\nErgebnis: fehler\n")
        last = system.last_update()
        self.assertEqual((last["ok"], last["done"]), (False, True))


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = AppState(Config(Path(TMP) / "system-config.json"))
        cls.server = create_server(cls.state, "127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, path, data=None, headers=None):
        url = "http://127.0.0.1:%d%s" % (self.port, path)
        h = {"X-Print-Manager": "1", "Content-Type": "application/json"}
        h.update(headers or {})
        r = urllib.request.Request(url) if data is None else urllib.request.Request(
            url, data=json.dumps(data).encode(), method="POST", headers=h)
        try:
            with urllib.request.urlopen(r, timeout=10) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_not_installed(self):
        with mock.patch.object(system, "install_info", return_value={"error": "Aus dem Quellordner"}):
            status, data = self.call("/api/system")
            self.assertEqual((status, data["installed"], data["update"]), (200, False, None))
            for path, body in (("/api/system/check", {}), ("/api/system/update", {}), ("/api/system/prs", {}),
                               ("/api/system/test", {"number": 1}), ("/api/system/autostart", {"on": True})):
                self.assertEqual(self.call(path, body)[0], 409, path)

    def test_installed(self):
        info = {"source": "/q", "commit": "a" * 40, "launcher": "/l/print-manager", "installed": "x"}
        with mock.patch.object(system, "install_info", return_value=info), \
                mock.patch.object(self.state.updates, "get", return_value={"available": True, "checking": False}), \
                mock.patch.object(system, "set_autostart", return_value=True) as autostart, \
                mock.patch.object(system, "start_update") as start_update, \
                mock.patch.object(self.server, "shutdown") as shutdown:
            status, data = self.call("/api/system")
            self.assertEqual((status, data["installed"], data["update"]["available"]), (200, True, True))
            self.assertEqual(self.call("/api/system/autostart", {"on": "ja"})[0], 400)
            self.assertEqual(self.call("/api/system/autostart", {"on": True}), (200, {"autostart": True}))
            autostart.assert_called_with(True, "/l/print-manager")
            self.assertEqual(self.call("/api/system/test", {"number": "1"})[0], 400)
            status, data = self.call("/api/system/update", {})
            self.assertEqual(status, 200)
            self.assertEqual(data["started"], self.state.started)
            start_update.assert_called_once()
            self.assertEqual(start_update.call_args[0][2], self.port)
            time.sleep(0.5)
            shutdown.assert_called_once()

    def test_requires_header(self):
        status, _ = self.call("/api/system/update", {}, headers={"X-Print-Manager": "0"})
        self.assertEqual(status, 403)

    def test_ping_and_state(self):
        with mock.patch.dict(os.environ, {"PRINT_MANAGER_TESTVERSION": "PR #2: Probe"}):
            self.assertEqual(self.call("/api/ping")[1]["testversion"], "PR #2: Probe")
            self.assertEqual(self.call("/api/state")[1]["testversion"], "PR #2: Probe")


if __name__ == "__main__":
    unittest.main()
