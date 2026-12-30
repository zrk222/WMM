"""Synthetic release protocol tests. No builds, credentials or network calls."""

import hashlib
import importlib.util
import io
import json
import os
import runpy
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "wmm_release", Path(__file__).resolve().parents[1] / "tools/publish_desktop_release.py"
)
assert spec is not None and spec.loader is not None
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

SHA = "a" * 40
TAG = "v0.1.0-preview.1"
THUMBPRINT = "A" * 40


def add_provenance(folder, sha=SHA):
    """Create fixture-only downloadable evidence through the actual staging path."""
    verifier = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/verify_release_provenance.py"))
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        stage = root / "stage"
        stage.mkdir()
        for name in verifier["payload_names"]():
            shutil.copyfile(folder / name, stage / name)
        bundle = root / "action-bundle.json"
        bundle.write_text('{"synthetic":"not cryptographic evidence"}')

        def fake_verify(args, **kwargs):
            path = Path(args[3])
            output = [
                {
                    "attestation": {"bundle": "synthetic fixture"},
                    "verificationResult": {
                        "statement": {
                            "predicateType": verifier["PREDICATE"],
                            "subject": [{"name": path.name, "digest": {"sha256": release.digest(path)}}],
                        }
                    },
                }
            ]
            return subprocess.CompletedProcess(args, 0, json.dumps(output), "")

        with patch("subprocess.run", side_effect=fake_verify):
            verifier["verify"](stage, sha, root / "receipt.json", bundle)
        for name in (verifier["BUNDLE_NAME"], verifier["RECEIPT_NAME"]):
            shutil.copyfile(stage / name, folder / name)


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        for platform, name in release.ASSETS.items():
            prefix = "windows" if platform == "Windows" else "ubuntu"
            browser_runs = []
            for phase in ("fresh", "upgrade"):
                evidence = self.folder / (prefix + "-" + phase) / "evidence.json"
                evidence.parent.mkdir()
                proof = dict(
                    github_sha=SHA,
                    executable_sha256="c" * 64,
                    offline_restart="PASS_SAME_PRIVATE_WORKSPACE_AND_BROWSER_STORAGE",
                    network="BROWSER_REQUESTS_MONITORED_NO_EXTERNAL_OBSERVED",
                )
                evidence.write_text(json.dumps(proof), encoding="utf-8")
                browser_runs.append(json.dumps(dict(first_packet=proof, phase=prefix + "-" + phase)))
            asset = self.folder / name
            asset.write_bytes(b"synthetic installer " + platform.encode())
            result = self.folder / (prefix + "-lifecycle.json")
            result.write_text(
                "\n".join(browser_runs)
                + "\n"
                + json.dumps(
                    dict(
                        status="PASS",
                        install="VERIFIED",
                        upgrade="VERIFIED",
                        uninstall="VERIFIED",
                        removal="VERIFIED",
                        workspace="SYNTHETIC_PRESERVED",
                    )
                )
            )
            release.receipt(platform, SHA, asset, result, self.folder / (platform + ".json"), self.folder)
            (self.folder / ("sbom-" + platform + ".json")).write_text(
                json.dumps(
                    dict(
                        bomFormat="CycloneDX",
                        specVersion="1.5",
                        version=1,
                        metadata=dict(
                            component=dict(
                                type="application",
                                name="wmm",
                                version=SHA,
                                properties=[
                                    dict(name="wmm:platform", value=platform),
                                    dict(name="wmm:inventory_scope", value="build_environment"),
                                ],
                            )
                        ),
                        components=[],
                    )
                )
            )
            (self.folder / ("wmm-release-sbom-" + platform + ".cdx.json")).write_text(
                json.dumps(
                    dict(
                        bomFormat="CycloneDX",
                        specVersion="1.5",
                        version=1,
                        metadata=dict(
                            component=dict(
                                type="application",
                                name="wmm",
                                version=SHA,
                                properties=[
                                    dict(name="wmm:platform", value=platform),
                                    dict(name="wmm:inventory_scope", value="shipped_components"),
                                    dict(
                                        name="wmm:ip_inventory_sha256",
                                        value=hashlib.sha256(b"inventory").hexdigest(),
                                    ),
                                ],
                            )
                        ),
                        components=[dict(type="library", name="example", version="1")],
                    )
                )
            )

    def test_receipt_rejects_same_commit_proof_from_different_executable(self):
        proof = self.folder / "windows-fresh" / "evidence.json"
        data = json.loads(proof.read_text(encoding="utf-8"))
        proof.write_text(json.dumps(dict(data, executable_sha256="d" * 64)), encoding="utf-8")
        target = self.folder / "new.json"
        with self.assertRaisesRegex(ValueError, "Missing source-bound"):
            release.receipt(
                "Windows",
                SHA,
                self.folder / "WMM-Setup.exe",
                self.folder / "windows-lifecycle.json",
                target,
                self.folder,
            )
        self.assertFalse(target.exists())

    def test_both_passed_assets_and_manifest(self):
        paths = release.validate_assets(self.folder, SHA)
        self.assertEqual(len(paths), 9)
        manifest = (self.folder / "SHA256SUMS.txt").read_text()
        for name in release.ASSETS.values():
            self.assertIn(release.digest(self.folder / name) + "  " + name, manifest)

    def test_missing_or_stale_sbom_refused(self):
        (self.folder / "sbom-Linux.json").unlink()
        with self.assertRaises(ValueError):
            release.validate_assets(self.folder, SHA)
        path = self.folder / "sbom-Windows.json"
        value = json.loads(path.read_text())
        value["metadata"]["component"]["version"] = "b" * 40
        path.write_text(json.dumps(value))
        with self.assertRaises(ValueError):
            release.validate_assets(self.folder, SHA)

    def test_duplicate_sbom_property_rejected_before_publication(self):
        path = self.folder / "sbom-Windows.json"
        value = json.loads(path.read_text())
        properties = value["metadata"]["component"]["properties"]
        properties.append(properties[0])
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, "duplicated"):
            release.validate_assets(self.folder, SHA)

    def test_missing_platform_refused(self):
        (self.folder / "Linux.json").unlink()
        with self.assertRaises(ValueError):
            release.validate_assets(self.folder, SHA)

    def test_changed_installer_refused(self):
        (self.folder / "WMM-Setup.exe").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            release.validate_assets(self.folder, SHA)

    def test_failed_missing_and_stale_receipts_refused(self):
        path = self.folder / "Windows.json"
        original = json.loads(path.read_text())
        for field, value in [("status", "FAIL"), ("source_sha", "b" * 40), ("asset", "../escape")]:
            path.write_text(json.dumps(dict(original, **{field: value})))
            with self.assertRaises(ValueError):
                release.validate_assets(self.folder, SHA)
        original["lifecycle"]["upgrade"] = "FAIL"
        path.write_text(json.dumps(original))
        with self.assertRaises(ValueError):
            release.validate_assets(self.folder, SHA)

    def test_incomplete_lifecycle_cannot_be_sealed(self):
        path = self.folder / "lifecycle.json"
        path.write_text(json.dumps(dict(status="PASS")))
        with self.assertRaises(ValueError):
            release.receipt("Windows", SHA, self.folder / "WMM-Setup.exe", path, self.folder / "new.json")

    def test_missing_restart_evidence_refused(self):
        (self.folder / "windows-upgrade/evidence.json").unlink()
        with self.assertRaises(FileNotFoundError):
            release.receipt(
                "Windows",
                SHA,
                self.folder / "WMM-Setup.exe",
                self.folder / "lifecycle.json",
                self.folder / "new.json",
                self.folder,
            )

    def test_target_ref_repository_tag_and_exact_sha(self):
        good = [SHA, SHA, "refs/heads/main", release.REPOSITORY, TAG]
        release.validate_target(*good)
        for index, value in [
            (0, "main"),
            (1, "b" * 40),
            (2, "refs/heads/feature"),
            (3, "fork/WMM"),
            (4, "--clobber"),
            (4, "v1.2.3/escape"),
        ]:
            bad = good.copy()
            bad[index] = value
            with self.assertRaises(ValueError):
                release.validate_target(*bad)

    def mark_signed_fixture(self):
        path = self.folder / "Windows.json"
        data = json.loads(path.read_text())
        data["lifecycle"]["publisher_signature"] = {
            "thumbprint": THUMBPRINT,
            "installer_sha256": release.digest(self.folder / "WMM-Setup.exe"),
            "installer": "VALID_TIMESTAMPED",
            "uninstaller": "VALID_TIMESTAMPED",
        }
        path.write_text(json.dumps(data))

    def test_early_signing_config_requires_publisher_and_https_timestamp(self):
        release.validate_signing_config(THUMBPRINT, "https://timestamp.example.com")
        for thumbprint, timestamp in (
            ("", "https://timestamp.example.com"),
            (THUMBPRINT.lower(), "https://timestamp.example.com"),
            (THUMBPRINT, ""),
            (THUMBPRINT, "http://timestamp.example.com"),
            (THUMBPRINT, "https://timestamp.example.com/path?option=x"),
        ):
            with self.subTest(thumbprint=thumbprint, timestamp=timestamp), self.assertRaises(ValueError):
                release.validate_signing_config(thumbprint, timestamp)

    def test_unsigned_preview_is_explicit_and_scoped(self) -> None:
        with patch.dict(os.environ, WMM_UNSIGNED_WINDOWS_PREVIEW11="true"):
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11.1"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11.1.1"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11.1.2"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11.1.3"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11.1.4"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11.1.5"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11.1.6"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11.2"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11.2.1"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11.2.2"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.11.5"))
            self.assertIn("unsigned", release.windows_release_notice(self.folder, "v0.1.0-preview.12"))
            for tag in (
                "v0.1.0-preview.10",
                "v0.1.0-preview.11.1.7",
                "v0.1.0-preview.11.2.3",
                "v0.1.0-preview.11.3",
                "v0.1.0-preview.11.5.1",
                "v0.1.0-preview.12.1",
                "v0.1.0",
            ):
                with (
                    self.subTest(tag=tag),
                    self.assertRaisesRegex(ValueError, "limited to the explicitly listed preview"),
                ):
                    release.windows_release_notice(self.folder, tag)
            self.mark_signed_fixture()
            with self.assertRaisesRegex(ValueError, "unsigned Windows lifecycle receipt"):
                release.windows_release_notice(self.folder, "v0.1.0-preview.11")

    def test_signed_release_requires_exact_publisher_and_bytes(self):
        with self.assertRaisesRegex(ValueError, "Configure"):
            release.require_windows_signature(self.folder, "")
        with self.assertRaisesRegex(ValueError, "Missing verified"):
            release.require_windows_signature(self.folder, THUMBPRINT)
        self.mark_signed_fixture()
        release.require_windows_signature(self.folder, THUMBPRINT)
        with self.assertRaisesRegex(ValueError, "Missing verified"):
            release.require_windows_signature(self.folder, "B" * 40)
        (self.folder / "WMM-Setup.exe").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Missing verified"):
            release.require_windows_signature(self.folder, THUMBPRINT)

    def fake_gh(self, *args):
        self.calls.append(args)
        if args[:2] == ("api", "repos/" + release.REPOSITORY):
            return json.dumps(dict(private=False))
        if "--jq" in args:
            return SHA
        if "matching-refs" in " ".join(args):
            return json.dumps(self.refs)
        if "--paginate" in args:
            return " [[]]"
        if args[:2] == ("release", "view"):
            return json.dumps(
                dict(
                    isDraft=True,
                    isPrerelease=True,
                    targetCommitish=SHA,
                    assets=[
                        dict(name=p.name, size=p.stat().st_size) for p in release.validate_assets(self.folder, SHA)
                    ],
                )
            )
        return ""

    def test_existing_tag_refused_before_any_mutation(self):
        self.mark_signed_fixture()
        add_provenance(self.folder)
        self.calls, self.refs = [], [dict(ref="refs/tags/" + TAG)]
        with (
            patch.dict(
                os.environ,
                GITHUB_REF="refs/heads/main",
                GITHUB_REPOSITORY=release.REPOSITORY,
                WMM_WINDOWS_SIGNER_THUMBPRINT=THUMBPRINT,
            ),
            patch.object(release, "gh", self.fake_gh),
            self.assertRaises(ValueError),
        ):
            release.publish(self.folder, SHA, TAG)
        self.assertFalse(any(c[0] == "release" for c in self.calls))

    def test_upload_failure_preserves_draft_and_never_clobbers(self):
        tag = "v0.1.0-preview.11.2.2"
        self.mark_signed_fixture()
        add_provenance(self.folder)
        self.calls, self.refs = [], []

        def failed_upload(*args):
            if args[:2] == ("release", "upload"):
                self.calls.append(args)
                raise RuntimeError("synthetic interrupted upload")
            return self.fake_gh(*args)

        with (
            patch.dict(
                os.environ,
                GITHUB_REF="refs/heads/main",
                GITHUB_REPOSITORY=release.REPOSITORY,
                WMM_WINDOWS_SIGNER_THUMBPRINT=THUMBPRINT,
            ),
            patch.object(release, "gh", failed_upload),
            self.assertRaises(RuntimeError),
        ):
            release.publish(self.folder, SHA, tag)
        create = next(call for call in self.calls if call[:2] == ("release", "create"))
        self.assertIn("--draft", create)
        body = create[create.index("--notes") + 1]
        changes = (Path(__file__).resolve().parents[1] / "docs" / "releases" / f"{tag}.md").read_text(encoding="utf-8")
        self.assertTrue(changes.strip())
        self.assertTrue(body.startswith(changes.strip() + "\n\n"))
        self.assertIn("release-attestation.sigstore.json", body)
        self.assertIn("publisher signatures were verified", body)
        self.assertFalse(any(c[:2] == ("release", "edit") for c in self.calls))
        self.assertNotIn("--clobber", str(self.calls))

    def test_private_repository_refused(self):
        with (
            patch.object(release, "gh", side_effect=[json.dumps(dict(private=True)), SHA]),
            patch.dict(
                os.environ,
                GITHUB_REF="refs/heads/main",
                GITHUB_REPOSITORY=release.REPOSITORY,
                WMM_WINDOWS_SIGNER_THUMBPRINT=THUMBPRINT,
            ),
            self.assertRaises(ValueError),
        ):
            release.publish(self.folder, SHA, TAG)

    def test_publication_requires_full_anonymous_download_hashes(self):
        self.mark_signed_fixture()
        add_provenance(self.folder)
        self.calls, self.refs = [], []
        urls = []

        def download(url, timeout):
            urls.append(url)
            return io.BytesIO((self.folder / url.rsplit("/", 1)[-1]).read_bytes())

        with (
            patch.dict(
                os.environ,
                GITHUB_REF="refs/heads/main",
                GITHUB_REPOSITORY=release.REPOSITORY,
                WMM_WINDOWS_SIGNER_THUMBPRINT=THUMBPRINT,
            ),
            patch.object(release, "gh", self.fake_gh),
            patch.object(release, "urlopen", download),
        ):
            release.publish(self.folder, SHA, TAG)
        self.assertEqual(len(urls), 11)
        self.assertTrue(all(url.startswith("https://github.com/zrk222/WMM/releases/download/") for url in urls))
        self.assertTrue(any(c[:2] == ("release", "edit") for c in self.calls))


if __name__ == "__main__":
    unittest.main()
