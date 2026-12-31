"""Offline contract for the supplied Landing Ready; no browser or network."""

import json
import os
import re
import subprocess
import sys
import unittest
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import results

SITE = ROOT / "site"
BUILT = Path(os.environ.get("OMR_TEST_BUILT_DIR", SITE / "dist"))


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.ids, self.links, self.assets, self.tags, self.text = [], [], [], [], []
        self.remote = []
        self.footer_depth = 0
        self.header_depth = 0
        self.lang = None
        self.hidden_text = 0
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        raw_attrs = attrs
        attrs = dict(attrs)
        if tag == "footer":
            self.footer_depth += 1
        if tag == "header":
            self.header_depth += 1
        for key, value in raw_attrs:
            if key.endswith(("src", "href")) and not re.fullmatch(
                r"(?:/(?![/\\])|#)[^\s\\\x00-\x1f\x7f]*", value or ""
            ):
                self.remote.append(
                    (tag, key, value, attrs.get("class", ""), self.footer_depth > 0, self.header_depth > 0)
                )
        self.tags.append((tag, attrs))
        if tag == "html":
            self.lang = attrs.get("lang")
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a" and "href" in attrs:
            self.links.append(attrs["href"])
        if tag in ("script", "img"):
            self.assets.append(attrs.get("src", ""))
        if tag == "link" and attrs.get("rel") in ("stylesheet", "icon"):
            self.assets.append(attrs.get("href", ""))
        if tag in ("script", "style"):
            self.hidden_text += 1

    def handle_endtag(self, tag):
        if tag == "footer":
            self.footer_depth = max(0, self.footer_depth - 1)
        if tag == "header":
            self.header_depth = max(0, self.header_depth - 1)
        if tag in ("script", "style"):
            self.hidden_text -= 1

    def handle_data(self, data):
        if not self.hidden_text:
            self.text.append(data)


class LandingContract(unittest.TestCase):
    def assert_no_remote_loads(self, page, guides=0, savings=0):
        for asset in page.assets:
            self.assertTrue(not asset or (asset.startswith("/") and not asset.startswith("//")), asset)
        self.assertCountEqual(
            page.remote,
            [
                ("a", "href", "https://github.com/Zacaria/openmodelrouter", "header-github", False, True),
                *[
                    (
                        "a",
                        "href",
                        "https://github.com/Zacaria/openmodelrouter/blob/main/docs/claude-code.md",
                        "",
                        False,
                        False,
                    )
                ]
                * guides,
                *[
                    (
                        "a",
                        "href",
                        "https://github.com/Zacaria/openmodelrouter/blob/main/docs/savings.md",
                        "text-link",
                        False,
                        False,
                    )
                ]
                * savings,
                *[
                    ("a", "href", f"https://github.com/Zacaria/openmodelrouter/issues/{n}", "", False, False)
                    for n in (14, 15, 16, 18, 17, 20)
                ]
                * (1 if savings else 0),
                *[
                    ("a", "href", f"https://github.com/Zacaria/openmodelrouter/tree/main/{path}", "", False, False)
                    for path in ("tools/savings/tasks/validation", "tools/savings/tasks/tuning")
                ]
                * (1 if savings else 0),
                *[
                    ("a", "href", f"https://github.com/Zacaria/openmodelrouter/blob/main/{path}", "", False, False)
                    for path in (
                        "tools/savings/swebench-chat-tasks.txt",
                        "tools/savings/tbench-tasks.txt",
                        "docs/testing-a-router.md",
                    )
                ]
                * (1 if savings else 0),
                (
                    "a",
                    "href",
                    "https://github.com/Zacaria/openmodelrouter",
                    "source-materials github-unavailable",
                    True,
                    False,
                ),
            ],
        )

    def test_remote_loads_are_rejected_for_every_tag(self):
        allowed = '<header><a class="header-github" href="https://github.com/Zacaria/openmodelrouter">GitHub</a></header><footer><a class="source-materials github-unavailable" href="https://github.com/Zacaria/openmodelrouter">GitHub</a></footer>'
        self.assert_no_remote_loads(Page(allowed))
        for extra in (
            '<main><a class="header-github" href="https://github.com/Zacaria/openmodelrouter">GitHub</a></main>',
            '<header><iframe class="header-github" src="https://github.com/Zacaria/openmodelrouter"></iframe></header>',
            '<iframe src="https://blocked.invalid/frame"></iframe>',
            '<link rel="preload" href="https://blocked.invalid/font">',
            '<footer><a class="source-materials" href="https://open-model-router-materials-3.vercel.app/">Sources</a></footer>',
            '<iframe src="https://blocked.invalid/first" src="/local"></iframe>',
            '<svg><image xlink:href="https://blocked.invalid/image" /></svg>',
        ):
            with self.subTest(extra=extra), self.assertRaises(AssertionError):
                self.assert_no_remote_loads(Page(allowed + extra))

    def test_browser_normalized_urls_and_relocated_exception_are_rejected(self):
        anchor = '<a class="source-materials github-unavailable" href="https://github.com/Zacaria/openmodelrouter">GitHub</a>'
        allowed = (
            '<header><a class="header-github" href="https://github.com/Zacaria/openmodelrouter">GitHub</a></header><footer>'
            + anchor
            + "</footer>"
        )
        self.assert_no_remote_loads(Page(allowed))
        for value in (
            "https:&#10;//blocked.invalid/frame",
            "ht&#9;tps://blocked.invalid/frame",
            "/&#13;/blocked.invalid/frame",
            "/&#92;blocked.invalid/frame",
        ):
            with self.subTest(value=value), self.assertRaises(AssertionError):
                self.assert_no_remote_loads(Page(allowed + '<iframe src="' + value + '"></iframe>'))
        with self.assertRaises(AssertionError):
            self.assert_no_remote_loads(Page("<main>" + anchor + "</main>"))

    def test_source_keeps_reference_sections_and_interactive_contract(self):
        for lang in ("en", "fr"):
            html = (SITE / "src/templates" / (lang + ".html")).read_text()
            page = Page(html)
            self.assertEqual(page.lang, lang)
            self.assertEqual(len(page.ids), len(set(page.ids)))
            self.assertEqual(
                {
                    "main",
                    "route",
                    "claude",
                    "effort",
                    "recu",
                    "savings",
                    "ouvert",
                    "fonctionnement",
                    "faq",
                    "disponibilite",
                },
                {attrs["id"] for tag, attrs in page.tags if tag in ("main", "section") and "id" in attrs},
            )
            self.assertEqual(sum(tag == "h1" for tag, attrs in page.tags), 1)
            self.assertEqual(sum("data-download" in attrs for tag, attrs in page.tags), 2)
            images = {
                attrs.get("src"): attrs
                for tag, attrs in page.tags
                if tag == "img" and attrs.get("src", "").startswith("/assets/app/")
            }
            self.assertEqual(
                set(images), {f"/assets/app/{name}.webp" for name in ("status", "inspector", "effort", "receipt")}
            )
            for img in images.values():
                self.assertTrue(img.get("alt"))
                self.assertTrue(img.get("width") and img.get("height"))
            self.assertEqual(images["/assets/app/status.webp"].get("fetchpriority"), "high")
            for name in ("inspector", "effort", "receipt"):
                self.assertEqual(images[f"/assets/app/{name}.webp"].get("loading"), "lazy")
            self.assertIn('id="release-data"', html)
            self.assertIn('id="ui-copy"', html)
            self.assert_no_remote_loads(page, guides=2, savings=1)
            expected = (
                "Un seul nom de modèle. Tous les vôtres derrière."
                if lang == "fr"
                else "One model name. All your models behind it."
            )
            self.assertIn(expected, " ".join(" ".join(page.text).split()))
            self.assertIn("expérimental" if lang == "fr" else "experimental", " ".join(page.text).lower())
            self.assertIn("#ouvert", page.links)

    def test_open_problem_copy_and_evidence_links(self):
        tracked = set(subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines())
        for lang, heading in (
            ("en", "Routing does not yet reliably beat a well-chosen fixed mid-tier model"),
            ("fr", "Le routage ne bat pas encore de façon fiable un modèle intermédiaire fixe bien choisi"),
        ):
            html = (SITE / "src/templates" / (lang + ".html")).read_text()
            section = html.split('<section class="section" id="ouvert">', 1)[1].split("</section>", 1)[0]
            issue = re.search(
                r'<a href="https://github.com/Zacaria/openmodelrouter/issues/14"(.*?)</a', section, re.DOTALL
            ).group(1)
            self.assertIn(heading, " ".join(" ".join(Page(issue).text).split()))
            for link in Page(section).links:
                match = re.fullmatch(r"https://github.com/Zacaria/openmodelrouter/(blob|tree)/main/(.+)", link)
                if match:
                    kind, path = match.groups()
                    self.assertTrue(
                        path in tracked if kind == "blob" else any(p.startswith(path + "/") for p in tracked), link
                    )
        en = (SITE / "src/templates/en.html").read_text()
        method = en.split('<p class="tbench-method">', 1)[1].split("</p>", 1)[0]
        self.assertIn("All three setups use the same Codex subscription", " ".join(method.split()))

    def test_reader_copy_preserves_configuration_and_privacy_limits_not_internal_status(self):
        html = (SITE / "src/templates/fr.html").read_text()
        text = " ".join(" ".join(Page(html).text).lower().split())
        for needed in (
            "pour codex, oui",
            "les autres abonnements ne fournissent pas automatiquement",
            "local ne signifie pas hors ligne",
            "explicitement configuré et consenti",
            "code de confiance",
            "refuse la requête et dit pourquoi",
        ):
            self.assertIn(needed, text)
        for internal in (
            "non vérifiée",
            "backend synthétique",
            "en développement",
            "mock backend",
            "axe-core",
            "test pass",
            "sha git",
        ):
            self.assertNotIn(internal, text)
        css = (SITE / "src/ready.css").read_text()
        self.assertIn("prefers-reduced-motion", css)
        self.assertNotRegex(css, r"https?://|@import")
        for font in ("dm-sans.ttf", "space-grotesk.ttf", "ibm-plex-mono.ttf"):
            self.assertTrue((SITE / "assets/fonts" / font).is_file())
        self.assertTrue((SITE / "assets/logo.webp").is_file())

    def test_savings_section_shows_the_measured_figures_in_both_languages(self):
        _, source = results.load(ROOT / "results/terminal-bench/2026-11-18__sol-terra-omr")
        source = results.counted(source)
        path = SITE / "assets/savings/terminal-bench-2.0-2026-11-18.json"
        self.assertTrue(path.is_file(), "Terminal-Bench landing data missing")
        result = json.loads(path.read_text())
        self.assertEqual(result["task_count"], len({row["task"] for row in source}))
        self.assertEqual(set(result["arms"]), {"sol", "omr", "terra"})
        for arm in ("sol", "omr", "terra"):
            rows = [row for row in source if row["arm"] == arm and row["series"] == 1]
            self.assertEqual(result["arms"][arm]["solved"], results.measure(rows, "solved"))
            self.assertAlmostEqual(result["arms"][arm]["usd"], results.measure(rows, "usd"))
            self.assertEqual(
                result["arms"][arm]["tasks"], [{key: row[key] for key in ("task", "solved", "usd")} for row in rows]
            )
        for old in ("results-2026-11-18.json", "results-ladder-2026-11-18.json"):
            self.assertFalse((SITE / "assets/savings" / old).exists())
        for lang in ("en", "fr"):
            html = (SITE / "src/templates" / (lang + ".html")).read_text()
            section = html.split('<section class="section savings" id="savings">', 1)[1].split("</section>", 1)[0]
            for placeholder in ("<!--tbench-saved-->", "<!--tbench-tasks-->", "<!--tbench-chart-->"):
                self.assertIn(placeholder, section)
            self.assertIn("Terminal-Bench 2.0", " ".join(" ".join(Page(section).text).split()))
            for old in ("1.4084", "1,4084", "0.2819", "0,2819", "79%", "79 %", "savings-method"):
                self.assertNotIn(old, section)

    def test_claude_benchmark_data_matches_sources(self):
        specs = (
            ("claude-swebench-2026-12-22.json", "swebench/2026-12-22__claude-hard", ("opus", "omr", "haiku")),
            ("claude-direct-omr-2026-12-23.json", "hermes-cards/2026-12-23__claude-vs-omr", ("direct", "omr")),
        )
        for target, campaign, arms in specs:
            with self.subTest(target=target):
                path = SITE / "assets/savings" / target
                self.assertTrue(path.is_file(), f"Missing benchmark data: {target}")
                result = json.loads(path.read_text())
                _, trials = results.load(ROOT / "results" / campaign)
                trials = results.counted(trials)
                cases = {row["task"] for row in trials}
                self.assertEqual(result["task_count"], len(cases))
                self.assertEqual(set(result["arms"]), set(arms))
                for name in arms:
                    arm = result["arms"][name]
                    rows = {row["task"]: row for row in trials if row["arm"] == name}
                    self.assertEqual(len(rows), len(cases))
                    self.assertEqual(len(arm["tasks"]), len(cases))
                    self.assertEqual({entry["task"] for entry in arm["tasks"]}, cases)
                    for entry in arm["tasks"]:
                        row = rows[entry["task"]]
                        self.assertEqual(entry["solved"], row["solved"])
                        if campaign.startswith("hermes-cards/"):
                            details = row["details"]
                            self.assertAlmostEqual(
                                entry["usd"], round(details["claude_usd"], 2) + round(details["codex_usd"], 2)
                            )
                        else:
                            self.assertAlmostEqual(entry["usd"], row["usd"])
                    self.assertEqual(arm["solved"], results.measure(list(rows.values()), "solved"))
                    if campaign.startswith("hermes-cards/"):
                        total = sum(
                            round(sum(row["details"][key] for row in rows.values()), 2)
                            for key in ("claude_usd", "codex_usd")
                        )
                    else:
                        total = results.measure(list(rows.values()), "usd")
                    self.assertAlmostEqual(arm["usd"], total)

    def test_built_locales_resources_and_exact_download_bytes(self):
        if "--built" not in sys.argv:
            self.skipTest("build output checked by npm test --built")
        for lang, file in (("en", "index.html"), ("en", "en/index.html"), ("fr", "fr/index.html")):
            html = (BUILT / file).read_text()
            page = Page(html)
            self.assertEqual(page.lang, lang)
            self.assertEqual(len(page.ids), len(set(page.ids)))
            self.assertIn('tabindex="-1"', html)
            self.assert_no_remote_loads(page, guides=2, savings=1)
            self.assertNotIn("<!--release-data-->", html)
            self.assertNotIn("<!--packages-->", html)
            self.assertNotIn("<!--tbench", html)
            _, source = results.load(ROOT / "results/terminal-bench/2026-11-18__sol-terra-omr")
            source = results.counted(source)
            sol = results.measure([row for row in source if row["arm"] == "sol" and row["series"] == 1], "usd")
            omr = results.measure([row for row in source if row["arm"] == "omr" and row["series"] == 1], "usd")
            saved = round((sol - omr) / sol * 100)
            text = " ".join(" ".join(page.text).split())
            expected = (
                (f"${sol:.2f}", f"${omr:.2f}", "17/30 solved", "16/30 solved", "18/30 solved", "$2.57", f"{saved}%")
                if lang == "en"
                else (
                    f"{sol:.2f}".replace(".", ",") + " $",
                    f"{omr:.2f}".replace(".", ",") + " $",
                    "17/30 résolues",
                    "16/30 résolues",
                    "18/30 résolues",
                    "2,57 $",
                    f"{saved} %",
                )
            )
            claude_expected = (
                (
                    "$3.70",
                    "$1.89",
                    "$0.13",
                    "14/15 solved",
                    "10/15 solved",
                    "49%",
                    "$5.03",
                    "$1.74",
                    "10/10 passed",
                    "9/10 passed",
                    "65%",
                )
                if lang == "en"
                else (
                    "3,70 $",
                    "1,89 $",
                    "0,13 $",
                    "14/15 résolues",
                    "10/15 résolues",
                    "49 %",
                    "5,03 $",
                    "1,74 $",
                    "10/10 réussies",
                    "9/10 réussies",
                    "65 %",
                )
            )
            for value in (*expected, *claude_expected):
                self.assertIn(value, text)
            for asset in page.assets:
                if not asset:
                    continue
                self.assertTrue(asset.startswith("/"), asset)
                self.assertTrue((BUILT / asset.lstrip("/")).is_file(), asset)
            for link in page.links:
                if link.startswith("/downloads/"):
                    self.assertRegex(
                        link,
                        r"^/downloads/[0-9A-Za-z.-]+/omr-[0-9A-Za-z.-]+\.(?:dmg|exe|msi|deb|AppImage)(?:\.sha256)?$",
                    )
                    self.assertTrue((BUILT / link[1:]).is_file(), link)
                elif link in (
                    "/assets/savings/terminal-bench-2.0-2026-11-18.json",
                    "/assets/savings/claude-swebench-2026-12-22.json",
                    "/assets/savings/claude-direct-omr-2026-12-23.json",
                ):
                    self.assertTrue((BUILT / link[1:]).is_file(), link)
                else:
                    self.assertTrue(
                        link in [entry[2] for entry in page.remote]
                        or link
                        in (
                            "/en/",
                            "/fr/",
                            "https://github.com/Zacaria/openmodelrouter",
                            "https://github.com/Zacaria/openmodelrouter/blob/main/docs/claude-code.md",
                            "https://github.com/Zacaria/openmodelrouter/blob/main/docs/savings.md",
                        )
                        or (link.startswith("#") and link[1:] in page.ids),
                        link,
                    )
            release_match = re.search(
                r'<script id="release-data" type="application/json">(.*?)</script>', html, re.DOTALL
            )
            if release_match is None:
                self.fail("Missing built release data")
            release = json.loads(release_match[1])
            for package in release["packages"]:
                binary = BUILT / package["url"].lstrip("/")
                self.assertEqual(binary.stat().st_size, package["bytes"])
                self.assertEqual(sha256(binary.read_bytes()).hexdigest(), package["sha256"])
                self.assertEqual(
                    (BUILT / package["checksumUrl"].lstrip("/")).read_text(),
                    f"{package['sha256']}  {package['file']}\n",
                )
            text = " ".join(page.text).lower()
            for internal in ("backend synthétique", "non vérifiée", "en développement", "development build"):
                self.assertNotIn(internal, text)


if __name__ == "__main__":
    unittest.main(argv=[arg for arg in sys.argv if arg != "--built"], verbosity=2)
