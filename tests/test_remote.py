"""Offline tests for remote logins and clickable links: no cloud CLI is called."""
import importlib.machinery
import importlib.util
import os
import pty
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
os.environ["CLOUD_ID_CONFIG"] = "/nonexistent/cloud-id.json"
_loader = importlib.machinery.SourceFileLoader("cloud_id_remote", str(ROOT / "bin" / "cloud-id"))
cid = importlib.util.module_from_spec(importlib.util.spec_from_loader("cloud_id_remote", _loader))
_loader.exec_module(cid)

URL = b"https://example.com/device?code=AB-12&x=1"
LINK = b"\x1b]8;;" + URL + b"\x1b\\" + URL + b"\x1b]8;;\x1b\\"


class Links(unittest.TestCase):
    def test_wraps_bare_urls(self):
        self.assertEqual(cid.linkify(b"open " + URL + b".\r\n"), b"open " + LINK + b".\r\n")

    def test_existing_hyperlinks_are_kept(self):
        self.assertEqual(cid.linkify(LINK), LINK)

    def test_through_a_real_pty_with_a_split_url(self):
        child = ("import sys,time;w=sys.stdout;w.write('go https://example.com/dev');w.flush();time.sleep(.05);"
                 "w.write('ice?code=AB-12&x=1\\n');w.flush();print('got',input('code: '));sys.exit(3)")
        pid, fd = pty.fork()
        if pid == 0:
            os._exit(cid.run_login([sys.executable, "-c", child], True))
        out, sent = b"", False
        while True:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            out += data
            if b"code: " in out and not sent:
                os.write(fd, b"1234\n")
                sent = True
        status = os.waitpid(pid, 0)[1]
        self.assertEqual(os.waitstatus_to_exitcode(status), 3)     # exit code passes through
        self.assertIn(LINK, out)
        self.assertIn(b"got 1234", out)                            # typed input reaches the CLI


class Remote(unittest.TestCase):
    def test_detection_and_override(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(cid.is_remote())
            self.assertTrue(cid.is_remote(["--remote"]))
            os.environ["SSH_CONNECTION"] = "a 1 b 22"
            self.assertTrue(cid.is_remote())
            os.environ["CLOUD_ID_REMOTE"] = "0"
            self.assertFalse(cid.is_remote())

    def test_commands(self):
        self.assertIn("--use-device-code", cid.remote_login(["aws", "sso", "login", "--profile", "p"])[0])
        self.assertIn("--remote", cid.remote_login(["aws", "login", "--profile", "p"])[0])
        self.assertIn("--no-launch-browser", cid.remote_login(["gcloud", "auth", "login", "a"])[0])
        cmd, hint = cid.remote_login(["env", "KUBECONFIG=/x", "oc", "login", "--web"])
        self.assertIn("--callback-port", cmd)
        self.assertIn("8280", hint)
        self.assertIn("8181", cid.remote_login(["env", "-u", "X", "oci", "session", "authenticate"])[1])


if __name__ == "__main__":
    unittest.main()
