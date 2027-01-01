"""Fixed owned runtime lifecycle, endpoint admission and uncertain-build boundaries."""

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from mission_control.common import Invalid
from mission_control.hypit_runtime import (
    build_identity,
    cleanup,
    identity,
    invoke,
    local_graph,
    observe,
    recover_build,
    render,
    source_current,
    stage,
    submit,
)
from mission_control.video_download_qr import DownloadQR
from tests.test_hypit_authoring import scene

KEY = "bld_20261024_TEST1234"


def plan():
    return dict(
        ok=True,
        preflight=dict(ok=True),
        requestIssueCount=0,
        producerFailureCount=0,
        providerRequestCount=0,
        unresolvedRequestCount=0,
        unsupportedRequestCount=0,
        requestCount=3,
        localRequestCount=3,
        needs=[dict(endpoint="html.local"), dict(endpoint="media.local")],
    )


def status() -> dict[str, Any]:
    return dict(build=dict(id=KEY, work=dict(state="done", outcome="complete"), result=dict(state="complete")))


class RuntimeTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("WMM_HYPIT_NATIVE_TEST") == "1", "explicit local Hypit runtime proof")
    def test_actual_hypit_compiles_and_renders_managed_video(self):
        ffmpeg = shutil.which("ffmpeg")
        hypit = shutil.which("hypit")
        assert ffmpeg and hypit and shutil.which("ffprobe")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = root / "original.mp4"
            folder = root / "project"
            folder.mkdir()
            subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-nostdin",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=red:s=64x64:r=24:d=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=64x64:r=24:d=1",
                    "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1:a=0[out]",
                    "-map",
                    "[out]",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(original),
                ],
                check=True,
                capture_output=True,
                timeout=40,
            )
            raw = original.read_bytes()
            media = {
                "id": "11111111-1111-1111-1111-111111111111",
                "sha256": hashlib.sha256(raw).hexdigest(),
                "in_frame": 24,
                "audio": "MUTE",
            }
            value = dict(
                title="Synthetic",
                shape="PORTRAIT",
                schema="growth.hypit-footage-scene.v1",
                scenes=[dict(text="Demo", seconds=1, media=media)],
            )
            try:
                target: DownloadQR = {
                    "schema": "wmm.video-download-qr.v1",
                    "url": "https://apps.apple.com/app/id123456789",
                }
                receipt = render(folder, value, sources={0: raw}, download_qr=target)
                self.assertEqual(receipt["download_qr"], target)
            except Exception:
                # Preserve the original failure while attempting to stop only this test's runtime.
                if (folder / ".hypit/runtimes/local/runtime.sqlite").is_file():
                    subprocess.run(
                        [hypit, "runtime", "down", "--runtime", "runtime.json", "--json"],
                        cwd=folder,
                        capture_output=True,
                        timeout=60,
                        check=False,
                    )
                raise
            self.assertEqual(receipt["publication"], "NOT_RUN")
            self.assertGreater(receipt["artifact"]["bytes"], 0)
            local_graph(receipt["local_plan"])
            output = subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(folder / "video.mp4"),
                    "-vf",
                    "crop=2:2:200:500,format=rgb24",
                    "-frames:v",
                    "1",
                    "-f",
                    "rawvideo",
                    "pipe:1",
                ],
                check=True,
                capture_output=True,
                timeout=20,
            ).stdout
            self.assertGreater(output[2], 100)
            self.assertLess(output[0], 60)

    def test_real_managed_snapshot_is_cut_at_the_selected_normalized_frame(self):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg or not shutil.which("ffprobe"):
            self.skipTest("FFmpeg and FFprobe are required for real frame verification")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = root / "source.mp4"
            folder = root / "project"
            folder.mkdir()
            subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-nostdin",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=red:s=64x64:r=24:d=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=64x64:r=24:d=1",
                    "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1:a=0[out]",
                    "-map",
                    "[out]",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(original),
                ],
                check=True,
                capture_output=True,
                timeout=40,
            )
            raw = original.read_bytes()
            media = {
                "id": "11111111-1111-1111-1111-111111111111",
                "sha256": hashlib.sha256(raw).hexdigest(),
                "in_frame": 24,
                "audio": "MUTE",
            }
            value = dict(
                title="Frame fixture",
                shape="PORTRAIT",
                schema="growth.hypit-footage-scene.v1",
                scenes=[dict(text="Actual frame", seconds=1, media=media)],
            )
            receipt = stage(folder, value, sources={0: raw})
            output = subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(folder / "assets/scene0.mp4"),
                    "-frames:v",
                    "1",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    "pipe:1",
                ],
                check=True,
                capture_output=True,
                timeout=20,
            ).stdout
            self.assertGreater(output[2], 150)
            self.assertLess(output[0], 50)
            source_current(folder, receipt)
            (folder / "assets/scene0.mp4").write_bytes(b"changed")
            with self.assertRaises(Invalid):
                source_current(folder, receipt)

    def test_stage_only_fixed_files_and_reject_existing_or_unknown_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            result = stage(folder, scene())
            self.assertEqual(result["duration_seconds"], 5)
            self.assertEqual(
                {p.name for p in folder.iterdir()},
                {"package.json", "film.svml", "style.svs", "build.svrun", "runtime.json", "font.ttf"},
            )
            with self.assertRaisesRegex(Invalid, "empty"):
                stage(folder, scene())
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(Invalid):
                stage(Path(temporary), dict(scene(), command="arbitrary"))
            self.assertEqual(list(Path(temporary).iterdir()), [])

    def test_local_graph_rejects_provider_missing_and_unknown_endpoints(self):
        local_graph(plan())
        for key, value in (
            ("providerRequestCount", 1),
            ("requestIssueCount", 1),
            ("requestCount", 0),
            ("localRequestCount", 2),
            ("ok", False),
            ("preflight", {}),
            ("preflight", None),
            ("needs", []),
            ("needs", [dict(endpoint="paid.remote")]),
        ):
            with self.subTest(key=key), self.assertRaises(Invalid):
                local_graph(dict(plan(), **{key: value}))
        for value in ({}, dict(build=dict(id="--command")), dict(build=[])):
            with self.assertRaises(Invalid):
                build_identity(value)

    def test_invocation_hash_boundary_and_closed_errors(self):
        runtime = dict(launcher="hypit", launcher_sha256="fixture")
        with (
            patch("mission_control.hypit_runtime.identity", return_value=runtime),
            patch("mission_control.hypit_runtime.capture") as call,
        ):
            call.return_value = dict(code=1, stdout="", stderr="PRIVATE_ACCOUNT_VALUE")
            with self.assertRaises(Invalid) as caught:
                invoke(runtime, Path("."), ["check", "build.svrun"])
            self.assertNotIn("PRIVATE_ACCOUNT_VALUE", str(caught.exception))
            self.assertEqual(call.call_args.kwargs["timeout"], 180)
            self.assertEqual(call.call_args.args[0], ["hypit", "check", "build.svrun", "--json"])
            call.return_value = dict(code=0, stdout="[]", stderr="")
            with self.assertRaises(Invalid):
                invoke(runtime, Path("."), ["check", "build.svrun"])
            call.return_value = dict(code=0, stdout="not JSON", stderr="")
            with self.assertRaises(Invalid):
                invoke(runtime, Path("."), ["check", "build.svrun"])
            call.side_effect = OSError("PRIVATE_HOST_PATH")
            with self.assertRaises(Invalid) as caught:
                invoke(runtime, Path("."), ["check", "build.svrun"])
            self.assertNotIn("PRIVATE_HOST_PATH", str(caught.exception))
        with patch("mission_control.hypit_runtime.identity", return_value=runtime), self.assertRaises(Invalid):
            invoke(dict(runtime, launcher_sha256="changed"), Path("."), [])
        with (
            patch(
                "mission_control.hypit_runtime.identity",
                side_effect=[runtime, dict(runtime, launcher_sha256="changed")],
            ),
            patch("mission_control.hypit_runtime.capture", return_value=dict(code=0, stdout="{}", stderr="")),
            self.assertRaisesRegex(Invalid, "during rendering"),
        ):
            invoke(runtime, Path("."), ["check", "build.svrun"])
        with patch("mission_control.hypit_runtime.shutil.which", return_value=None), self.assertRaises(Invalid):
            identity()
        with tempfile.TemporaryDirectory() as temporary:
            launcher = Path(temporary) / "hypit.exe"
            launcher.write_bytes(b"Installed launcher fixture")
            with patch("mission_control.hypit_runtime.shutil.which", return_value=str(launcher)):
                self.assertEqual(identity()["launcher"], str(launcher.resolve()))

    def fake_commands(self, commands, endpoint_plan=None, cancel_after_submit=False):
        def run(runtime, folder, arguments, alive=lambda: None):
            commands.append(arguments)
            if arguments[0] == "check":
                return dict(ok=True)
            if arguments[0] == "plan":
                return endpoint_plan if endpoint_plan is not None else plan()
            if arguments[0] == "build":
                return dict(build=dict(id=KEY))
            if arguments[0] == "status":
                if cancel_after_submit:
                    raise Invalid("Synthetic cancellation")
                return status()
            if arguments[0] == "get":
                (folder / "video.mp4").write_bytes(b"synthetic decoder fixture")
                return dict(path=str(folder / "video.mp4"))
            if arguments[0] == "cancel":
                return dict(build=dict(id=KEY))
            if arguments[:2] == ["runtime", "down"]:
                return dict(worker="stopped")
            raise AssertionError(arguments)

        return run

    def test_single_submit_actual_identity_export_validation_and_shutdown_order(self):
        commands = []
        submitted = []
        private_plan = dict(
            plan(),
            private_path="PRIVATE_PATH",
            preflight=dict(ok=True, diagnostic="PRIVATE_DIAGNOSTIC"),
            needs=[
                dict(endpoint="media.local", request="PRIVATE_PAYLOAD"),
                dict(endpoint="html.local", path="PRIVATE_PATH"),
            ],
        )
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch(
                "mission_control.hypit_runtime.identity", return_value=dict(launcher="hypit", launcher_sha256="fixture")
            ),
            patch("mission_control.hypit_runtime.invoke", side_effect=self.fake_commands(commands, private_plan)),
            patch("mission_control.hypit_runtime.validate_video", return_value=dict(sha256="fixture")),
            patch("mission_control.hypit_runtime.silent_video", return_value=None),
        ):
            result = render(Path(temporary), scene(), submitted=submitted.append)
        self.assertEqual(submitted, [KEY])
        self.assertEqual([args[0] for args in commands], ["check", "plan", "build", "status", "get", "runtime"])
        self.assertEqual(result["build_id"], KEY)
        self.assertEqual(result["cleanup"]["worker"], "STOPPED")
        self.assertEqual(result["publication"], "NOT_RUN")
        self.assertEqual(result["local_plan"], plan())
        self.assertEqual(result["local_plan"]["providerRequestCount"], 0)
        self.assertEqual(result["local_plan"]["localRequestCount"], result["local_plan"]["requestCount"])
        local_graph(result["local_plan"])

    def test_unknown_endpoint_prevents_build_and_submitted_failure_cancels_then_stops(self):
        for invalid_plan, cancelled in ((dict(plan(), needs=[dict(endpoint="remote")]), False), (None, True)):
            commands = []
            with (
                tempfile.TemporaryDirectory() as temporary,
                patch(
                    "mission_control.hypit_runtime.identity",
                    return_value=dict(launcher="hypit", launcher_sha256="fixture"),
                ),
                patch(
                    "mission_control.hypit_runtime.invoke",
                    side_effect=self.fake_commands(commands, invalid_plan, cancelled),
                ),
                self.assertRaises(Invalid),
            ):
                render(Path(temporary), scene())
            names = [args[0] for args in commands]
            if cancelled:
                self.assertEqual(names.count("build"), 1)
                self.assertEqual(names[-2:], ["cancel", "runtime"])
            else:
                self.assertNotIn("build", names)
                self.assertEqual(names[-1], "runtime")

    def test_source_mutation_and_missing_font_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            receipt = stage(folder, scene())
            source_current(folder, receipt)
            (folder / "font.ttf").write_bytes(b"changed font")
            with self.assertRaisesRegex(Invalid, "source changed"):
                source_current(folder, receipt)
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("mission_control.hypit_runtime.capability", return_value=dict(font=None)),
        ):
            with self.assertRaises(Invalid):
                stage(Path(temporary), scene())
            self.assertEqual(list(Path(temporary).iterdir()), [])
        commands = []
        fake = self.fake_commands(commands)

        def bad_check(runtime, folder, arguments, alive=lambda: None):
            if arguments[0] == "check":
                return dict(ok=False)
            return fake(runtime, folder, arguments, alive)

        with (
            tempfile.TemporaryDirectory() as temporary,
            patch(
                "mission_control.hypit_runtime.identity", return_value=dict(launcher="hypit", launcher_sha256="fixture")
            ),
            patch("mission_control.hypit_runtime.invoke", side_effect=bad_check),
            self.assertRaises(Invalid),
        ):
            render(Path(temporary), scene())
        self.assertEqual([args[0] for args in commands], ["runtime"])

    def test_observation_timeout_and_identity_mismatch_never_resubmit(self):
        pending = dict(build=dict(id=KEY, work=dict(state="working"), result=dict(state="pending")))
        with (
            patch("mission_control.hypit_runtime.invoke", return_value=pending) as call,
            patch("mission_control.hypit_runtime.time.monotonic", side_effect=[0, 1, 151]),
            patch("mission_control.hypit_runtime.time.sleep"),
        ):
            with self.assertRaisesRegex(Invalid, "same retained build"):
                observe({}, Path("."), KEY, lambda: None)
            call.assert_called_once()
            self.assertEqual(call.call_args.args[2][0], "status")
        wrong = status()
        wrong["build"]["id"] = "bld_OTHER_12345678"
        with (
            patch("mission_control.hypit_runtime.invoke", return_value=wrong),
            self.assertRaisesRegex(Invalid, "different build"),
        ):
            observe({}, Path("."), KEY, lambda: None)

    def test_failed_build_and_cleanup_are_explicit_and_shutdown_is_attempted(self):
        failed = status()
        failed["build"]["work"]["outcome"] = "failed"
        with patch("mission_control.hypit_runtime.invoke", return_value=failed), self.assertRaises(Invalid):
            observe({}, Path("."), KEY, lambda: None)
        calls = []

        def fail_cancel(runtime, folder, args):
            calls.append(args[0])
            if args[0] == "cancel":
                raise Invalid("Cancellation not confirmed")
            return dict(worker="stopped")

        with patch("mission_control.hypit_runtime.invoke", side_effect=fail_cancel):
            result = cleanup({}, Path("."), KEY, True)
        self.assertEqual(calls, ["cancel", "runtime"])
        self.assertEqual(result["worker"], "UNCONFIRMED")
        self.assertEqual(result["cancellation"], "REQUESTED")
        self.assertIn("shutdown", result["warning"] or "")
        with patch("mission_control.hypit_runtime.invoke", return_value=dict(worker="running")):
            result = cleanup({}, Path("."), None, False)
        self.assertEqual(result["worker"], "UNCONFIRMED")
        self.assertEqual(result["cancellation"], "NOT_NEEDED")
        self.assertIn("shutdown", result["warning"] or "")

    def test_lost_submission_receipt_recovers_exact_private_build_without_resubmitting(self):
        replies = [Invalid("Synthetic lost response"), dict(builds=[dict(id=KEY)]), dict(builds=[])]
        with patch("mission_control.hypit_runtime.invoke", side_effect=replies) as call:
            key, mode = submit({}, Path("."), lambda: None)
        self.assertEqual(key, KEY)
        self.assertEqual(mode, "RECOVERED_FROM_PRIVATE_PROJECT")
        self.assertEqual([c.args[2][0] for c in call.call_args_list], ["build", "builds", "activity"])
        for history, active in (
            (dict(builds=[]), dict(builds=[])),
            (dict(builds=[dict(id=KEY)], next="more"), dict(builds=[])),
            (dict(builds=[dict(id=KEY)]), dict(builds=[dict(id="bld_OTHER_12345678")])),
            (dict(builds=None), dict(builds=[])),
        ):
            with (
                self.subTest(history=history),
                patch("mission_control.hypit_runtime.invoke", side_effect=[history, active]),
                self.assertRaises(Invalid),
            ):
                recover_build({}, Path("."))
