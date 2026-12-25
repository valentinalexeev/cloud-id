"""Offline tests for the OKD support: no cluster, no oc, no tokens needed."""
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["CLOUD_ID_CONFIG"] = "/nonexistent/cloud-id.json"   # deterministic: ignore the real config
_loader = importlib.machinery.SourceFileLoader("cloud_id", str(ROOT / "bin" / "cloud-id"))
cid = importlib.util.module_from_spec(importlib.util.spec_from_loader("cloud_id", _loader))
_loader.exec_module(cid)


def kubeconfig():
    """Shaped like `oc config view -o json`: tokens are already redacted."""
    ctx = lambda n, cl, u, ns=None: {"name": n, "context": {"cluster": cl, "user": u, **({"namespace": ns} if ns else {})}}
    return {
        "clusters": [{"name": "c-m", "cluster": {"server": "https://api.east.example.com:6443"}},
                     {"name": "c-p", "cluster": {"server": "https://api.west.example.com:6443"}},
                     {"name": "gke", "cluster": {"server": "https://35.1.1.1"}},
                     {"name": "kind", "cluster": {"server": "https://127.0.0.1:1"}}],
        "users": [{"name": "alice/c-m", "user": {"token": "<REDACTED>"}},
                  {"name": "bob/c-m", "user": {"token": "<REDACTED>"}},
                  {"name": "alice/c-p", "user": {"token": "<REDACTED>"}},
                  {"name": "gke", "user": {"exec": {"command": "gke-gcloud-auth-plugin"}}},
                  {"name": "kind", "user": {"client-certificate-data": "DATA"}}],
        "contexts": [ctx("a/c-m/alice", "c-m", "alice/c-m", "a"), ctx("b/c-m/alice", "c-m", "alice/c-m", "b"),
                     ctx("a/c-m/bob", "c-m", "bob/c-m", "a"), ctx("p/c-p/alice", "c-p", "alice/c-p", "p"),
                     ctx("gke", "gke", "gke"), ctx("kind", "kind", "kind")],
    }


class Classify(unittest.TestCase):
    def test_statuses(self):
        cases = {
            "error: You must be logged in to the server (Unauthorized)": "LOGIN",
            "Error from server (Unauthorized): Unauthorized": "LOGIN",
            "Unable to connect to the server: context deadline exceeded": "UNREACHABLE",
            "dial tcp: lookup api.x: no such host": "UNREACHABLE",
            "dial tcp 10.0.0.1:6443: connect: connection refused": "UNREACHABLE",
            "timeout": "UNREACHABLE",
            "Unable to connect to the server: x509: certificate signed by unknown authority": "CERT",
            "something odd": "ERR",
        }
        for err, want in cases.items():
            self.assertEqual(cid.classify_okd_error(err)[0], want, err)

    def test_unreachable_is_not_a_login_problem(self):
        self.assertNotIn("refresh", cid.classify_okd_error("Unable to connect to the server: i/o timeout")[1])


class Build(unittest.TestCase):
    def setUp(self):
        self.ctxs = cid.okd_build(kubeconfig())

    def test_only_token_contexts(self):
        self.assertEqual({c["name"] for c in self.ctxs},
                         {"a/c-m/alice", "b/c-m/alice", "a/c-m/bob", "p/c-p/alice"})

    def test_alias_from_host_and_disambiguated_by_user(self):
        al = {c["name"]: c["alias"] for c in self.ctxs}
        self.assertEqual(al["p/c-p/alice"], "west")
        self.assertEqual(al["a/c-m/alice"], "east-alice")     # two users on east -> suffix
        self.assertEqual(al["b/c-m/alice"], "east-alice")     # namespaces share one identity
        self.assertEqual(al["a/c-m/bob"], "east-bob")

    def test_config_alias_overrides_for_whole_identity(self):
        ctxs = cid.okd_build(kubeconfig(), {"me": "b/c-m/alice"})
        self.assertEqual({c["alias"] for c in ctxs if c["user"] == "alice/c-m"}, {"me"})

    def test_lookup(self):
        self.assertEqual(len(cid.okd_lookup("east-alice", self.ctxs)), 2)
        self.assertEqual(len(cid.okd_lookup("p/c-p/alice", self.ctxs)), 1)
        self.assertEqual(cid.okd_lookup("east", self.ctxs), [])     # ambiguous prefix is not an alias


class Safety(unittest.TestCase):
    def test_breakglass_users(self):
        ctx = {"name": "x", "alias": "x"}
        self.assertTrue(cid.okd_is_breakglass(ctx, "kube:admin"))
        self.assertTrue(cid.okd_is_breakglass(ctx, "system:admin"))
        self.assertFalse(cid.okd_is_breakglass(ctx, "alice"))

    def test_breakglass_by_config(self):
        old = cid.BG_OKD
        cid.BG_OKD = {"prod"}
        try:
            self.assertTrue(cid.okd_is_breakglass({"name": "n", "alias": "prod"}, "alice"))
        finally:
            cid.BG_OKD = old

    def test_override_holds_no_secrets_and_is_private(self):
        with tempfile.TemporaryDirectory() as d:
            cid.KUBE_CACHE = Path(d) / "kube"
            p = cid.okd_override('ns/host:6443/user')
            text = p.read_text()
            self.assertEqual(text.count("\n"), 3)
            self.assertIn('current-context: "ns/host:6443/user"', text)
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            self.assertEqual(cid.KUBE_CACHE.stat().st_mode & 0o777, 0o700)

    def test_base_chain_strips_own_overrides(self):
        with tempfile.TemporaryDirectory() as d:
            cid.KUBE_CACHE = Path(d) / "kube"
            os.environ["KUBECONFIG"] = f"{cid.KUBE_CACHE}/x.yaml:/real/config"
            try:
                self.assertEqual(cid.kube_base_chain(), "/real/config")
            finally:
                del os.environ["KUBECONFIG"]


class Plan(unittest.TestCase):
    def results(self, status):
        ctxs = cid.okd_build(kubeconfig())
        return [{"ctx": c, "status": status.get(c["alias"], "OK"), "user": "", "note": "n"} for c in ctxs]

    def test_login_planned_once_per_identity(self):
        plan, _ = cid.okd_plan(None, self.results({"east-alice": "LOGIN"}), [])
        self.assertEqual(len(plan), 1)
        cmd = plan[0][1]
        self.assertIn("--web", cmd)
        self.assertTrue(cmd[1].startswith("KUBECONFIG="))
        self.assertNotIn("cloud-id/kube", cmd[1])

    def test_unreachable_is_never_planned(self):
        plan, notes = cid.okd_plan(None, self.results({"west": "UNREACHABLE"}), ["west"])
        self.assertEqual(plan, [])
        self.assertTrue(any("UNREACHABLE" in n for n in notes))

    def test_targets_scope(self):
        res = self.results({"east-bob": "LOGIN", "west": "LOGIN"})
        self.assertEqual(len(cid.okd_plan(None, res, ["aws"])[0]), 0)
        self.assertEqual(len(cid.okd_plan(None, res, ["west"])[0]), 1)
        self.assertEqual(len(cid.okd_plan(None, res, ["okd"])[0]), 2)


if __name__ == "__main__":
    unittest.main()
