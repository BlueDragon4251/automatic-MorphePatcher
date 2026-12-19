import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import resolve_music as resolver
import plan_music as planner


def releases(tag):
    return {"tag_name": "v" + tag, "prerelease": "-" in tag}


def versions(*items):
    return [{"version": v, "channel": "experimental"} for v in items]


class ResolverTests(unittest.TestCase):
    def setUp(self):
        self.stable = releases("2.6.0")
        self.dev = releases("2.7.0-dev.6")
        self.target = versions("9.50.51", "9.49.54")

    def test_parser_excludes_youtube(self):
        text = (
            "<summary>📦 YouTube&nbsp;21 patches</summary>\n"
            "**🎯 Supported versions:**\n| 21.50.523 |\n</details>"
            "<summary>📦 YouTube Music&nbsp;71 patches</summary>\n"
            "**🎯 Supported versions:**\n| 🧪&nbsp;9.50.51 | 9.35.54 |\n</details>"
        )
        self.assertEqual(resolver.parse_music_supported_versions(text), [
            {"version": "9.50.51", "channel": "experimental"},
            {"version": "9.35.54", "channel": "stable"},
        ])

    def test_initial_prefers_stable_on_tie(self):
        chosen = resolver.choose_release({}, self.stable, self.dev, self.target, self.target)
        self.assertEqual(chosen[0], self.stable)

    def test_new_dev_target(self):
        state = {"youtube_music_version": "9.50.51", "patch_version": "2.6.0",
                 "last_stable_patch_version": "2.6.0"}
        chosen = resolver.choose_release(state, self.stable, self.dev, self.target, versions("9.51.51"))
        self.assertEqual(chosen[0], self.dev)
        self.assertEqual(chosen[2]["version"], "9.51.51")

    def test_dev_only_increment_keeps_exact_release(self):
        state = {"youtube_music_version": "9.50.51", "patch_version": "2.7.0-dev.4",
                 "last_stable_patch_version": "2.6.0"}
        exact = releases("2.7.0-dev.4")
        with patch.object(resolver, "get_json", return_value=exact), patch.object(resolver, "release_versions", return_value=self.target):
            chosen = resolver.choose_release(state, self.stable, self.dev, self.target, self.target)
        self.assertEqual(chosen[0], exact)

    def test_stable_promotion_despite_newer_dev(self):
        state = {"youtube_music_version": "9.50.51", "patch_version": "2.7.0-dev.4",
                 "last_stable_patch_version": "2.6.0"}
        stable = releases("2.7.0")
        chosen = resolver.choose_release(state, stable, releases("2.8.0-dev.1"), self.target, self.target)
        self.assertEqual(chosen[0], stable)

    def test_stable_newer_than_previous_stable_even_if_dev_version_higher(self):
        state = {"youtube_music_version": "9.50.51", "patch_version": "2.8.0-dev.1",
                 "last_stable_patch_version": "2.6.0"}
        stable = releases("2.7.0")
        chosen = resolver.choose_release(state, stable, releases("2.8.0-dev.2"), self.target, self.target)
        self.assertEqual(chosen[0], stable)

    def test_no_downgrade_if_stable_does_not_support_target(self):
        state = {"youtube_music_version": "9.51.51", "patch_version": "2.7.0-dev.6",
                 "last_stable_patch_version": "2.6.0"}
        chosen = resolver.choose_release(state, releases("2.7.0"), self.dev, self.target, versions("9.51.51"))
        self.assertEqual(chosen[0], self.dev)
        self.assertEqual(chosen[2]["version"], "9.51.51")


class PlanTests(unittest.TestCase):
    def run_plan(self, state, asset=True, **updates):
        resolved = dict(youtube_music_version="9.50.51", patch_version="2.6.0",
                        patch_prerelease=False, release_tag="music-release", asset_name="music.apk")
        resolved.update(updates)
        assets = [{"name": n, "state": "uploaded", "size": 1} for n in ("music.apk", "build-info.json")] if asset else []
        docs = {"build/resolved.json": resolved, "build/original.json": {"channel": "beta"},
                "state-youtube-music.json": state}
        with patch.object(planner, "read_json", side_effect=lambda path, default: docs[path]), \
             patch.object(planner, "github_json", return_value={"assets": assets}), \
             patch.object(planner, "output") as output, \
             patch.dict(os.environ, {"GITHUB_REPOSITORY": "owner/repo", "FORCE": "false"}), \
             redirect_stdout(StringIO()):
            planner.main()
        return output.call_args.args[0]

    def setUp(self):
        self.state = {"youtube_music_version": "9.50.51", "patch_version": "2.6.0",
                      "release_tag": "music-release", "selected_patch_count": 71,
                      "applied_patch_count": 71, "original_channel": "stable"}

    def test_initial_build(self):
        self.assertTrue(self.run_plan({}, asset=False)["needs_build"])

    def test_original_channel_metadata_only(self):
        self.assertFalse(self.run_plan(self.state)["needs_build"])
        self.assertFalse(self.run_plan(self.state)["needs_notify"])

    def test_reuse_interrupted_publication(self):
        result = self.run_plan({})
        self.assertFalse(result["needs_build"])
        self.assertTrue(result["needs_notify"])

    def test_missing_asset_repair(self):
        self.assertTrue(self.run_plan(self.state, asset=False)["needs_build"])

    def test_unverified_patch_repair(self):
        self.assertTrue(self.run_plan(dict(self.state, applied_patch_count=1))["needs_build"])


if __name__ == "__main__":
    unittest.main()
