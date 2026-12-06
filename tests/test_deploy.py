"""验证下载归档与部署记录指向同一提交。"""

import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import deploy


class DeployRefTest(unittest.TestCase):
    def test_invalid_state_can_be_reopened(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / deploy.STATE_FILE
            default = deploy.load_state(folder)
            for data in (None, [], {}, {"repo": 3, "ref": "main"},
                         {"repo": "owner/project", "ref": "main", "ref_type": []}):
                with self.subTest(data=data):
                    path.write_text(json.dumps(data), encoding="utf-8")
                    self.assertEqual(deploy.load_state(folder), default)
            path.write_text('{"repo":"owner/project","ref":"stable","commit":42}', encoding="utf-8")
            recovered = deploy.load_state(folder)
            self.assertEqual((recovered["repo"], recovered["ref"], recovered["ref_type"], recovered["commit"]),
                             ("owner/project", "stable", "branch", ""))

    def test_branch_with_hash_keeps_its_full_archive_path(self):
        self.assertEqual(deploy._archive_url("owner/project", "branch", "fix/issue#7"),
                         "https://github.com/owner/project/archive/refs/heads/fix/issue%237.zip")

    def _deploy_branch(self, sha):
        archive = io.BytesIO()
        with ZipFile(archive, "w") as output:
            output.writestr("source/main.py", "# new version\n")
            output.writestr("source/configs/settings.json", "archive")
        archive.seek(0)
        opener = Mock()
        opener.open.return_value = archive

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / "configs" / "settings.json"
            config.parent.mkdir()
            config.write_text("local", encoding="utf-8")
            deploy._save_state(root, {"commit": "previous"})
            with (patch.object(deploy, "get_remote_commit", return_value=sha) as resolve,
                  patch.object(deploy, "_build_opener", return_value=opener),
                  patch("builtins.print")):
                self.assertTrue(deploy.deploy_ref(root, "owner/project", "branch", "full-fixed"))
            self.assertEqual(resolve.call_args.args, ("owner/project", "refs/heads/full-fixed"))
            self.assertEqual(config.read_text(encoding="utf-8"), "local")
            self.assertTrue((root / "main.py").is_file())
            self.assertEqual(deploy.load_state(root)["commit"], sha)
        return opener.open.call_args.args[0]

    def test_resolved_branch_downloads_commit_archive(self):
        sha = "123abc" * 6 + "1234"
        self.assertEqual(self._deploy_branch(sha), f"https://github.com/owner/project/archive/{sha}.zip")

    def test_unresolved_branch_does_not_record_previous_sha(self):
        url = self._deploy_branch("")
        self.assertEqual(url, "https://github.com/owner/project/archive/refs/heads/full-fixed.zip")

    def test_auto_update_distinguishes_unreachable_remote_from_same_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            state = {"repo": "owner/project", "ref_type": "tag", "ref": "stable", "commit": "abc"}
            deploy._save_state(folder, state)
            with patch.object(deploy, "get_remote_commit", side_effect=["", "abc"]) as remote:
                self.assertIsNone(deploy.deploy_ref(folder, "owner/project", "tag", "stable", force=False))
                self.assertIs(deploy.deploy_ref(folder, "owner/project", "tag", "stable", force=False), False)
                self.assertEqual(remote.call_args.args[1], "refs/tags/stable")
