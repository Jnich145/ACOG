import os
import subprocess
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import review


@patch.dict(
    os.environ,
    {
        "REQUEST": "12",
        "HEAD_SHA": "a" * 40,
        "HOSTED": "false",
        "GITHUB_REPOSITORY": "example/project",
        "ANTHROPIC_API_KEY": "",
    },
)
class ReviewChecks(unittest.TestCase):
    def setUp(self):
        self.pr = {
            "state": "open",
            "base": {"ref": "main", "sha": "b" * 40, "repo": {"private": False}},
            "head": {"sha": "a" * 40, "repo": {"full_name": "example/project"}},
            "changed_files": 1,
        }
        self.diff = {"files": [{"filename": "src/index.ts", "patch": "+hello"}]}

    @patch("review.summary")
    @patch("review.hosted")
    @patch("review.github")
    def test_default_handoff_makes_no_provider_call(self, github, hosted, summary):
        github.return_value = self.pr
        review.dispatch()
        hosted.assert_not_called()
        self.assertIn("No model review performed", summary.call_args.args[0])

    @patch("review.github")
    def test_requires_same_repository_and_current_head(self, github):
        github.return_value = self.pr
        for head in ("-", "a" * 39, "c" * 40):
            with self.assertRaises(ValueError):
                review.revisions("12", head)
        self.pr["head"]["repo"] = None
        with self.assertRaises(ValueError):
            review.revisions("12", "a" * 40)

    def test_container_build_files_are_reviewed(self):
        body, skipped = review.select(
            [
                {"filename": "apps/api/Dockerfile", "patch": "+FROM python"},
                {"filename": "apps/ui/Dockerfile.demo", "patch": "+FROM node"},
            ]
        )
        self.assertFalse(skipped)
        self.assertIn("+FROM node", body)

    def test_limits(self):
        paths = [
            "prototype/foo.ts",
            ".env.json",
            "keys/credentials.json",
            "sample.resume.json",
            "package-lock.json",
            "shot.png",
            "src/good.ts",
        ]
        files = [{"filename": p, "patch": "+hello"} for p in paths]
        files.extend(
            [
                {"filename": "x.ts"},
                {"filename": "y.ts", "patch": "x" * (review.LIMIT + 1)},
            ]
        )
        body, skipped = review.select(files)
        self.assertEqual(len(skipped), 8)
        self.assertEqual(skipped["y.ts"], "patch budget")
        self.assertIn("src/good.ts", body)
        self.assertIn("y.ts", body)
        self.assertNotIn("credentials", body)
        with self.assertRaises(ValueError):
            review.select(files[:2])

    @patch("review.request_json")
    def test_refuses_missing_key_and_incomplete_responses(self, request):
        with self.assertRaises(ValueError):
            review.hosted("patch")
        request.assert_not_called()
        os.environ["ANTHROPIC_API_KEY"] = "unused"
        request.return_value = {"content": [], "stop_reason": "max_tokens"}
        with self.assertRaises(ValueError):
            review.hosted("patch")

    @patch("review.summary")
    @patch("review.hosted")
    @patch("review.github")
    def test_checks_revision_after_response(self, github, hosted, summary):
        os.environ["HOSTED"] = "true"
        github.side_effect = [
            self.pr,
            self.diff,
            self.pr,
            dict(self.pr, state="closed"),
        ]
        hosted.return_value = "discard"
        with self.assertRaises(ValueError):
            review.dispatch()
        self.assertNotIn("discard", str(summary.call_args_list))

    @patch("review.summary")
    @patch("review.hosted")
    @patch("review.github")
    def test_summary_treats_output_as_text(self, github, hosted, summary):
        os.environ["HOSTED"] = "true"
        github.side_effect = [self.pr, self.diff, self.pr, self.pr]
        hosted.return_value = "</pre><img src=x>"
        review.dispatch()
        self.assertNotIn("<img", summary.call_args.args[0])
        self.assertIn("src/index.ts", hosted.call_args.args[0])

    def test_local_patch_from_subdirectory(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        with (
            patch.dict(os.environ, env, clear=True),
            TemporaryDirectory() as tmp,
            chdir(tmp),
        ):
            subprocess.run(["git", "init", "-q"], check=True)

            review.git("config", "diff.relative", "true")

            def commit():
                review.git("add", "file.ts")
                review.git(
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=example@example.invalid",
                    "-c",
                    "commit.gpgsign=false",
                    "commit",
                    "-qm",
                    "test fixture\n\nChangelog: changed",
                )

            Path("file.ts").write_text("old")
            commit()
            Path("file.ts").write_text("updated")
            commit()
            Path("subdir").mkdir()
            with chdir("subdir"):
                self.assertIn("+updated", review.local_patch("HEAD~", "HEAD"))
