"""Workflow routing checks preserve the reviewed full job definitions."""

import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The browser profile provisions Chromium and the local render runtime and runs
# both owner-bound OneSignal journeys, creative batches, organic research,
# exact-approved publication, private campaign reports and shared action states.
# All backend tests and native/package jobs are retained; Windows uses duration-based assignment.
# One Ubuntu shard also runs the isolated native Secret Service acceptance.
BASELINES = {
    ".github/workflows/checks.yml": "ec6354a8c559d0386801ceb28e93c78d13d84f112ec90e231760070c52739f8e",
    ".github/workflows/platform-checks.yml": "581eca168c84eecde70748f3f605fc345e20e71eedb2b37643cb7a7307a329c4",
    ".github/workflows/desktop-packages.yml": "e69d5843de7698ca16a9a705011f689f8b006234de61611d3cb478caabe9876f",
}
GROUP = "${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}"


def job_digest(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    if path == ".github/workflows/checks.yml":
        gate = text.split("      - name: Enforce automatically enrolled source ratchets\n", 1)
        if len(gate) == 2:
            text = (
                gate[0]
                + "      - name: Install pinned runtime and formatter"
                + gate[1].split("      - name: Install pinned runtime and formatter", 1)[1]
            )
        text = text.replace("        with:\n          fetch-depth: 0\n", "", 1)
    raw = (
        json.dumps(json.loads(text)["jobs"], separators=(",", ":"), ensure_ascii=False)
        if path.endswith("platform-checks.yml")
        else text[text.index("\njobs:") :]
    )
    return hashlib.sha256(raw.encode()).hexdigest()


class CurrentCandidateCITests(unittest.TestCase):
    def test_browser_profile_keeps_batch_and_both_onesignal_journeys(self):
        text = (ROOT / ".github/workflows/checks.yml").read_text(encoding="utf-8")
        browser = text.split("  browser:\n", 1)[1].split("  windows:\n", 1)[0]
        self.assertIn("timeout-minutes: 45", browser)
        self.assertIn("WMM_BROWSER_TEST_PROFILE: '1'", browser)
        self.assertIn(
            "python -m unittest tests.test_creative_batches_browser tests.test_onesignal_ui_browser tests.test_onesignal_browser_integration tests.test_organic_research_browser tests.test_market_research_browser tests.test_organic_policy_gui_browser tests.test_publication_browser -v",
            browser,
        )
        self.assertIn("python -m unittest tests.test_automation_rules_browser -v", browser)
        self.assertIn("python -m unittest tests.test_source_first_setup -v", browser)
        self.assertIn("name: publication-browser-evidence", browser)
        self.assertIn("path: .factory/multichannel/browser/", browser)
        self.assertIn("retention-days: 3", browser)
        self.assertIn(
            "python -m unittest tests.test_insights_history_browser tests.test_observational_campaign_browser tests.test_action_buttons_browser -v",
            browser,
        )
        self.assertIn("python tools/test_owner_onboarding_browser.py", browser)
        self.assertIn("python tools/test_goal_journey_browser.py", browser)
        self.assertIn("python tools/test_install_report_browser.py", browser)
        self.assertIn("python tools/test_campaign_monitor_browser.py", browser)
        self.assertIn("python tools/test_apple_analytics_browser.py", browser)
        self.assertIn("python tools/test_campaign_owner_report_browser.py", browser)
        self.assertIn(".factory/paid-pause-readback/owner-report-browser.json", browser)
        self.assertIn("python tools/test_organic_taste_browser.py", browser)
        self.assertIn("python tools/test_goal_packet_history_browser.py", browser)
        self.assertIn("python tools/test_weekly_review_actions_browser.py", browser)
        self.assertIn("python tools/test_client_dashboard_browser.py", browser)
        self.assertIn("python tools/test_authority_expiry_browser.py", browser)
        self.assertIn("python tools/test_agent_task_presets_browser.py", browser)
        self.assertEqual(text.count("python -m pip install --only-binary :all: -r docs/requirements-auth.txt"), 3)

    def test_ratchet_reads_exact_base_without_executing_enrollment(self):
        text = (ROOT / ".github/workflows/checks.yml").read_text()
        self.assertIn('python tools/source_ratchet.py --base "$RATCHET_BASE" --head HEAD', text)
        self.assertIn("github.event.pull_request.base.sha || github.event.before", text)
        self.assertNotIn("source_ratchet.py --write", text)

    def test_property_profiles_and_replay_caches_stay_isolated(self):
        text = (ROOT / ".github/workflows/checks.yml").read_text()
        self.assertIn("HYPOTHESIS_PROFILE: wmm-ci", text)
        self.assertEqual(text.count("-r docs/requirements-properties.txt"), 3)
        self.assertEqual(text.count("actions/cache/restore@55cc8345863c7cc4c66a329aec7e433d2d1c52a9"), 2)
        self.assertEqual(text.count("actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9"), 2)
        self.assertEqual(text.count("path: .factory/hypothesis/examples"), 4)
        self.assertEqual(text.count("restore-keys:"), 2)
        for block in text.split("restore-keys: |\n")[1:]:
            prefix = block.splitlines()[0]
            self.assertIn("hashFiles('docs/requirements-properties.txt')", prefix)
            self.assertIn("github.event.pull_request.number || 'main'", prefix)
            self.assertIn("matrix.shard", prefix)
            self.assertNotIn("github.run_id", prefix)
        self.assertNotIn("pull_request_target", text)

    def test_report_type_imports_are_hash_pinned_without_runtime_provisioning(self):
        text = (ROOT / ".github/workflows/checks.yml").read_text(encoding="utf-8")
        maintained = text.split("  maintainability:\n", 1)[1].split("  browser:\n", 1)[0]
        self.assertIn(
            "--require-hashes --no-deps --only-binary :all: -r docs/requirements-report-types.txt", maintained
        )
        self.assertNotIn("playwright install", maintained)
        requirements = (ROOT / "docs/requirements-report-types.txt").read_text(encoding="utf-8")
        for dependency in ("playwright==1.57.0", "PyJWT==2.15.1", "cryptography==49.0.0"):
            self.assertIn(dependency + " --hash=sha256:", requirements)

    def test_browser_profile_provisions_the_shared_pinned_pdf_reader_and_japanese_font(self) -> None:
        text = (ROOT / ".github/workflows/checks.yml").read_text(encoding="utf-8")
        browser = text.split("  browser:\n", 1)[1].split("  windows:\n", 1)[0]
        self.assertIn("--require-hashes --no-deps --only-binary :all: -r docs/requirements-report-pdf.txt", browser)
        self.assertIn("fonts-noto-cjk", browser)
        self.assertIn("python tools/test_client_dashboard_browser.py", browser)
        self.assertIn("python tools/test_page_reporting_browser.py", browser)
        self.assertIn("python tools/test_growth_review_ui_browser.py", browser)
        maintained = (ROOT / "docs/requirements-report-types.txt").read_text(encoding="utf-8")
        pdf = (ROOT / "docs/requirements-report-pdf.txt").read_text(encoding="utf-8")
        self.assertIn("-r requirements-report-pdf.txt", maintained)
        self.assertRegex(pdf, r"(?m)^PyMuPDF==1\.27\.2\.2 --hash=sha256:[0-9a-f]{64}(?: |$)")

    def test_native_library_types_run_with_pinned_local_tooling(self):
        text = (ROOT / ".github/workflows/checks.yml").read_text(encoding="utf-8")
        maintained = text.split("  maintainability:\n", 1)[1].split("  browser:\n", 1)[0]
        self.assertIn("node tools/check_js_types.mjs", maintained)
        self.assertIn("node --test tests/feature_library_types.test.mjs", maintained)
        self.assertIn("WMM_CHECK_JS_TYPES_REQUIRED: '1'", maintained)
        self.assertLess(maintained.index("npm ci --ignore-scripts"), maintained.index("node tools/check_js_types.mjs"))

    def test_full_job_definitions_and_test_matrices_are_preserved(self):
        for path, expected in BASELINES.items():
            with self.subTest(path=path):
                self.assertEqual(job_digest(path), expected)

    def test_feature_pr_and_main_push_remain_canonical_events(self):
        text = (ROOT / ".github/workflows/checks.yml").read_text(encoding="utf-8")
        events = text.split("on:\n", 1)[1].split("concurrency:", 1)[0]
        self.assertEqual(
            events.strip(),
            "push:\n    branches: [main]\n    paths-ignore:\n      - '**.md'\n  pull_request:\n    paths-ignore:\n      - '**.md'\n  workflow_dispatch:\n    inputs:\n      base_sha:\n        description: Exact reviewed main base SHA for a bot-created update branch\n        required: true\n        type: string",
        )

    def test_bot_dispatch_requires_an_exact_checked_base_without_waiving_ratchets(self):
        text = (ROOT / ".github/workflows/checks.yml").read_text(encoding="utf-8")
        self.assertIn("github.event.pull_request.base.sha || github.event.before || inputs.base_sha", text)
        self.assertIn('if [[ ! "$RATCHET_BASE" =~ ^[0-9a-f]{40}$ ]]; then exit 2; fi', text)
        self.assertIn('python tools/source_ratchet.py --base "$RATCHET_BASE" --head HEAD', text)

    def test_ffmpeg_download_uses_closed_validated_pin_data_and_fixed_official_origin(self):
        text = (ROOT / ".github/workflows/checks.yml").read_text(encoding="utf-8")
        self.assertIn("$pinJson = python tools/dependency_freshness.py validate-pin", text)
        self.assertLess(text.index("if ($LASTEXITCODE -ne 0)"), text.index("$pin = $pinJson | ConvertFrom-Json"))
        self.assertIn(
            "https://github.com/GyanD/codexffmpeg/releases/download/$version/ffmpeg-$version-full_build.zip", text
        )
        self.assertIn(".Hash.ToLowerInvariant() -ne $pin.sha256", text)

    def test_each_workflow_cancels_only_its_own_superseded_candidate(self):
        for path in BASELINES:
            text = (ROOT / path).read_text(encoding="utf-8")
            with self.subTest(path=path):
                if path.endswith("platform-checks.yml"):
                    self.assertEqual(json.loads(text)["concurrency"], {"group": GROUP, "cancel-in-progress": True})
                else:
                    self.assertIn("  group: " + GROUP + "\n  cancel-in-progress: true\n", text)


if __name__ == "__main__":
    unittest.main()
