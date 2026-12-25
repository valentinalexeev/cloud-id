"""Offline tests for the OCI support: no oci CLI, no network, no keys needed."""
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["CLOUD_ID_CONFIG"] = "/nonexistent/cloud-id.json"
_loader = importlib.machinery.SourceFileLoader("cloud_id_oci", str(ROOT / "bin" / "cloud-id"))
cid = importlib.util.module_from_spec(importlib.util.spec_from_loader("cloud_id_oci", _loader))
_loader.exec_module(cid)

CONFIG = """[DEFAULT]
region=eu-frankfurt-1

[svc]
user = ocid1.user.oc1..aaaauser
fingerprint = aa:bb
tenancy = ocid1.tenancy.oc1..aaaatenancy
key_file = {d}/svc.pem

[admin]
tenancy=ocid1.tenancy.oc1..aaaatenancy
region=us-ashburn-1
key_file={d}/sess/oci_api_key.pem
security_token_file={d}/sess/token
"""


def make_home(d):
    d = Path(d)
    (d / "sess").mkdir()
    (d / "svc.pem").write_text("x")
    (d / "sess" / "oci_api_key.pem").write_text("x")
    (d / "sess" / "token").write_text("x")
    (d / "orphan").mkdir()
    (d / "orphan" / "api_key.pem").write_text("x")
    (d / "svc_public.pem").write_text("x")
    (d / "config").write_text(CONFIG.format(d=d))
    return d / "config"


class Profiles(unittest.TestCase):
    def test_kinds_defaults_and_files(self):
        with tempfile.TemporaryDirectory() as d:
            ps = cid.oci_profiles(make_home(d))
            self.assertEqual(set(ps), {"svc", "admin", "DEFAULT"})
            self.assertEqual(ps["svc"]["kind"], "api-key")
            self.assertEqual(ps["admin"]["kind"], "session")
            self.assertEqual(ps["svc"]["region"], "eu-frankfurt-1")      # inherited from [DEFAULT]
            self.assertTrue(ps["svc"]["key_ok"] and ps["admin"]["token_ok"])

    def test_orphan_private_keys_only(self):
        with tempfile.TemporaryDirectory() as d:
            ps = cid.oci_profiles(make_home(d))
            found = cid.oci_orphan_keys(ps, Path(d))
            self.assertEqual([f.name for f in found], ["api_key.pem"])     # public keys and used keys ignored


class Classify(unittest.TestCase):
    def test_statuses(self):
        cases = [
            ("ERROR: This CLI session has expired, so it cannot currently be used to run commands\n"
             "Do you want to re-authenticate your CLI session profile? [Y/n]: Abort:", "session", "LOGIN"),
            ("Session has expired", "session", "LOGIN"),
            ("ServiceError: {'status': 401, 'code': 'NotAuthenticated'}", "api-key", "DEAD"),
            ("ServiceError: {'status': 401, 'code': 'NotAuthenticated'}", "session", "LOGIN"),
            ("ERROR: The config file at ~/.oci/config is invalid:\n+Config Errors---+", "api-key", "BAD"),
            ("Max retries exceeded with url: /n/ (Caused by ConnectTimeoutError)", "api-key", "UNREACHABLE"),
            ("timeout", "api-key", "UNREACHABLE"),
            ("something odd", "api-key", "ERR"),
        ]
        for err, kind, want in cases:
            self.assertEqual(cid.classify_oci_error(err, kind)[0], want, err)

    def test_unreachable_is_not_a_login_problem(self):
        self.assertNotIn("refresh", cid.classify_oci_error("timeout", "session")[1])


class Check(unittest.TestCase):
    def test_missing_files_do_not_call_the_cli(self):
        base = {"kind": "api-key", "tenancy": "t", "region": "r", "user": "u", "key_file": "/x", "token_file": "",
                "key_ok": False, "token_ok": False}
        self.assertEqual(cid.oci_check("a", base)["status"], "NOCREDS")
        self.assertEqual(cid.oci_check("a", {**base, "kind": "session", "token_file": "/t"})["status"], "LOGIN")
        self.assertEqual(cid.oci_check("a", {**base, "tenancy": ""})["status"], "BAD")


AWS = {"admin"}      # admin exists in AWS too


class Plan(unittest.TestCase):
    def results(self, **st):
        mk = lambda n, k, s: {"name": n, "kind": k, "status": s, "region": "r1", "note": "n"}
        return [mk("admin", "session", st.get("admin", "OK")), mk("svc", "api-key", st.get("svc", "OK"))]

    def test_session_login_is_planned_with_browser_command(self):
        plan, _ = cid.oci_plan(self.results(admin="LOGIN"), ["oci"], AWS)
        cmd = plan[0][1]
        self.assertEqual(cmd[:5], ["env", "-u", "OCI_CLI_PROFILE", "-u", "OCI_CLI_AUTH"])
        self.assertEqual(cmd[5:], ["oci", "session", "authenticate", "--profile-name", "admin", "--region", "r1"])

    def test_api_key_never_planned(self):
        plan, notes = cid.oci_plan(self.results(svc="LOGIN"), ["svc"], AWS)
        self.assertEqual(plan, [])
        self.assertTrue(any("api-key" in n for n in notes))

    def test_bare_admin_does_not_refresh_oci(self):
        plan, notes = cid.oci_plan(self.results(admin="LOGIN"), ["admin"], AWS)
        self.assertEqual(plan, [])
        self.assertTrue(any("oci:admin" in n for n in notes))
        plan, _ = cid.oci_plan(self.results(admin="LOGIN"), ["oci:admin"], AWS)
        self.assertEqual(len(plan), 1)

    def test_scope_and_breakglass(self):
        self.assertEqual(cid.oci_plan(self.results(admin="LOGIN"), ["aws"], AWS)[0], [])
        old = cid.BG_OCI
        cid.BG_OCI = {"admin"}
        try:
            plan, notes = cid.oci_plan(self.results(admin="LOGIN"), [], AWS)
            self.assertEqual(plan, [])
            self.assertTrue(any("break-glass" in n for n in notes))
            self.assertEqual(len(cid.oci_plan(self.results(admin="LOGIN"), ["oci:admin"], AWS)[0]), 1)
        finally:
            cid.BG_OCI = old


class Resolve(unittest.TestCase):
    def run_resolve(self, spec):
        try:
            return cid._resolve_identities(spec, {"admin": {}, "default": {}}, [], [], {"admin": {}, "svc": {}})
        except SystemExit as e:
            return e.code

    def test_unprefixed_name_in_two_clouds_is_refused(self):
        self.assertEqual(self.run_resolve("admin"), 2)

    def test_prefix_and_unique_name(self):
        self.assertEqual(self.run_resolve("oci:admin")["oci"], "admin")
        self.assertEqual(self.run_resolve("aws:admin")["aws"], "admin")
        self.assertEqual(self.run_resolve("svc")["oci"], "svc")
        self.assertEqual(self.run_resolve("oci:svc,aws:admin")["aws"], "admin")


class Prepare(unittest.TestCase):
    def test_session_sets_auth_and_scrubs_overrides(self):
        old_check, old_env = cid.oci_check, dict(os.environ)
        cid.oci_check = lambda n, p: {"status": "OK", "ns": "ns1", "note": ""}
        os.environ.update({"OCI_CLI_AUTH": "instance_principal", "OCI_CLI_USER": "x", "OCI_CLI_CONFIG_FILE": "/c"})
        try:
            sets, pops, banner = cid.oci_prepare("admin", {"kind": "session", "tenancy": "ocid1.t.aaaaaaaa1234", "region": "r"})
            self.assertEqual(sets, {"OCI_CLI_PROFILE": "admin", "OCI_CLI_AUTH": "security_token"})
            self.assertIn("OCI_CLI_USER", pops)
            self.assertNotIn("OCI_CLI_CONFIG_FILE", pops)
            sets, pops, _ = cid.oci_prepare("svc", {"kind": "api-key", "tenancy": "t", "region": "r"})
            self.assertNotIn("OCI_CLI_AUTH", sets)
            self.assertIn("OCI_CLI_AUTH", pops)       # api-key profile must not inherit a stale auth mode
        finally:
            cid.oci_check = old_check
            os.environ.clear()
            os.environ.update(old_env)

    def test_breakglass_needs_flag(self):
        old_check, old_bg = cid.oci_check, cid.BG_OCI
        cid.oci_check = lambda n, p: {"status": "OK", "ns": "ns1", "note": ""}
        cid.BG_OCI = {"svc"}
        try:
            with self.assertRaises(SystemExit):
                cid.oci_prepare("svc", {"kind": "api-key", "tenancy": "t", "region": "r"})
            cid.oci_prepare("svc", {"kind": "api-key", "tenancy": "t", "region": "r"}, allow_bg=True)
        finally:
            cid.oci_check, cid.BG_OCI = old_check, old_bg

    def test_expired_is_refused(self):
        old_check = cid.oci_check
        cid.oci_check = lambda n, p: {"status": "LOGIN", "ns": "", "note": "expired"}
        try:
            with self.assertRaises(SystemExit):
                cid.oci_prepare("admin", {"kind": "session", "tenancy": "t", "region": "r"})
        finally:
            cid.oci_check = old_check


if __name__ == "__main__":
    unittest.main()
