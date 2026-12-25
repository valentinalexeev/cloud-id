"""Offline test: identities are discovered from the CLIs' own files, without a cloud-id config."""
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
os.environ["CLOUD_ID_CONFIG"] = "/nonexistent/cloud-id.json"
_loader = importlib.machinery.SourceFileLoader("cloud_id_detect", str(ROOT / "bin" / "cloud-id"))
cid = importlib.util.module_from_spec(importlib.util.spec_from_loader("cloud_id_detect", _loader))
_loader.exec_module(cid)


class Detection(unittest.TestCase):
    def test_no_config_needed(self):
        self.assertEqual(cid.load_conf(), {})

    def test_aws_profiles_from_both_files(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, creds = Path(d) / "config", Path(d) / "credentials"
            cfg.write_text("[profile demo]\nregion=us-east-1\n[sso-session corp]\nsso_region=us-east-1\n")
            creds.write_text("[keys]\naws_access_key_id=x\naws_secret_access_key=y\n")
            with mock.patch.object(cid, "AWS_CONFIG", cfg), mock.patch.object(cid, "AWS_CREDS", creds):
                self.assertEqual(set(cid.aws_profiles()), {"demo", "keys"})

    def test_gcloud_configurations(self):
        with tempfile.TemporaryDirectory() as d:
            confs = Path(d) / "configurations"
            confs.mkdir()
            (confs / "config_demo").write_text("[core]\naccount = you@example.com\n")
            (Path(d) / "active_config").write_text("demo")
            with mock.patch.dict(os.environ, {"CLOUDSDK_CONFIG": d}):
                found = cid.gcloud_configs()
            self.assertEqual([(c["name"], c["is_active"]) for c in found], [("demo", True)])


if __name__ == "__main__":
    unittest.main()
