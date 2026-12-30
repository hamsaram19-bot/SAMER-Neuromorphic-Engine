import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.run_frozen_holdout_collector import run_collector


class FrozenHoldoutLauncherTests(unittest.TestCase):
    def test_explicit_frozen_sha_is_mapped_only_inside_child_process(self):
        source = str(Path(__file__).resolve())
        with patch.dict(os.environ, {
            "GITHUB_SHA": "a" * 40,
            "HOLDOUT_FROZEN_COMMIT_SHA": "b" * 40,
        }), patch.object(sys, "argv", ["launcher", source]), patch(
            "scripts.run_frozen_holdout_collector.runpy.run_path"
        ) as run_path:
            run_collector(source)
            self.assertEqual(os.environ["GITHUB_SHA"], "b" * 40)
            run_path.assert_called_once_with(source, run_name="__main__")

    def test_invalid_frozen_sha_fails_closed(self):
        source = str(Path(__file__).resolve())
        with patch.dict(os.environ, {
            "GITHUB_SHA": "a" * 40,
            "HOLDOUT_FROZEN_COMMIT_SHA": "not-a-commit",
        }), self.assertRaises(SystemExit):
            run_collector(source)


if __name__ == "__main__":
    unittest.main()
