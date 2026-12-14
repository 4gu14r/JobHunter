import unittest

from app.applications.portal_status import REGISTERED_IN_PROGRESS
from app.browser.live_navigation import format_inspection, observe_page

G4F = (
    "https://g4f.portaldetalentos.senior.com.br/"
    "vacancy/73d73f62-91e4-45ad-8d2e-0851826d96ea"
)
LINKEDIN = "https://www.linkedin.com/jobs/view/99887766/"
OTHER_SENIOR = (
    "https://acme.portaldetalentos.senior.com.br/"
    "vacancy/11111111-2222-3333-4444-555555555555"
)


class ObservePageTests(unittest.TestCase):
    def test_senior_history_page_is_observed_without_employer_specific_rule(self):
        observed = observe_page(
            start_url=G4F,
            final_url=G4F,
            title="Assistente Técnico Administrativo",
            html=(
                "<p>Assistente Técnico Administrativo</p>"
                "<p>Candidatou-se em 06/12/2026</p><p>Em andamento</p>"
            ),
        )
        self.assertEqual(observed["action"], "senior_read")
        self.assertEqual(observed["portal_status"], REGISTERED_IN_PROGRESS)
        self.assertFalse(observed["submitted"])
        self.assertFalse(observed["clicked"])
        text = format_inspection(observed)
        self.assertIn("Enviou: não", text)
        self.assertIn("nenhum formulário foi preenchido", text)

    def test_external_senior_href_is_kept_for_a_later_get(self):
        html = f'<p>Candidatura externa</p><a href="{OTHER_SENIOR}">site da empresa</a>'
        observed = observe_page(
            start_url="https://alerts.jobs.example/r/1",
            final_url=LINKEDIN,
            title="Vaga",
            html=html,
        )
        self.assertTrue(observed["redirected"])
        self.assertEqual(observed["action"], "linkedin_external")
        self.assertEqual(observed["destination_url"], OTHER_SENIOR)
        self.assertEqual(observed["adapter"], "dynamic")
        self.assertFalse(observed["submitted"])

    def test_external_senior_href_is_dynamic_and_not_a_submit(self):
        html = f'<p>Candidatura externa</p><a href="{G4F}">site da empresa</a>'
        observed = observe_page(
            start_url=LINKEDIN,
            final_url=LINKEDIN,
            title="Vaga G4F",
            html=html,
        )
        self.assertEqual(observed["destination_url"], G4F)
        self.assertEqual(observed["adapter"], "dynamic")
        self.assertFalse(observed["submitted"])

    def test_easy_apply_does_not_invent_a_portal(self):
        observed = observe_page(
            start_url=LINKEDIN,
            final_url=LINKEDIN,
            title="Easy",
            html="<button>Easy Apply</button>",
        )
        self.assertEqual(observed["action"], "linkedin_easy_apply")
        self.assertEqual(observed["destination_url"], LINKEDIN)
        self.assertEqual(observed["destination_portal"], "linkedin")
        self.assertEqual(observed["adapter"], "linkedin_easy_apply")
        self.assertFalse(observed["submitted"])


class PlaywrightNavigationTests(unittest.TestCase):
    def _page(self, playwright, routes: dict[str, tuple[int, str, str]]):
        calls: list[tuple[str, str]] = []
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()

        def handle(route):
            request = route.request
            calls.append((request.method, request.url))
            if request.method != "GET":
                route.fulfill(status=405, body="blocked")
                return
            matched = routes.get(request.url.split("#", 1)[0])
            if matched is None:
                route.fulfill(status=404, body="missing")
                return
            status, location, body = matched
            headers = {"location": location} if location else {}
            route.fulfill(
                status=status,
                headers=headers,
                content_type="text/html",
                body=body,
            )

        page.route("**/*", handle)
        return browser, page, calls

    def test_redirect_follows_external_senior_with_get_only(self):
        from playwright.sync_api import sync_playwright

        from app.browser.live_navigation import inspect_in_page

        alert = "https://alerts.jobs.example/r/1"
        linkedin_html = (
            "<html><head><title>Vaga no LinkedIn</title></head><body>"
            "<p>Candidatura externa</p>"
            f'<a href="{OTHER_SENIOR}">Inscreva-se no site da empresa</a>'
            "</body></html>"
        )
        senior_html = (
            "<html><head><title>Analista de Suporte</title></head>"
            "<body><h1>Analista de Suporte</h1><p>ACME</p></body></html>"
        )
        routes = {
            alert: (302, LINKEDIN, ""),
            LINKEDIN: (200, "", linkedin_html),
            OTHER_SENIOR: (200, "", senior_html),
        }
        with sync_playwright() as playwright:
            browser, page, calls = self._page(playwright, routes)
            try:
                real_page = page

                class RedirectResponse:
                    status = 302
                    headers = {"location": LINKEDIN}

                class RedirectingPage:
                    def goto(self, url, **kwargs):
                        if url == alert:
                            calls.append(("GET", alert))
                            real_page.goto(LINKEDIN, **kwargs)
                            return RedirectResponse()
                        return real_page.goto(url, **kwargs)

                    def __getattr__(self, name):
                        return getattr(real_page, name)

                result = inspect_in_page(RedirectingPage(), alert)
            finally:
                browser.close()

        self.assertEqual(result["action"], "linkedin_external")
        self.assertTrue(result["redirected"])
        self.assertTrue(result["followed_external"])
        self.assertEqual(result["landed_portal"], "senior")
        self.assertEqual(result["landed_url"], OTHER_SENIOR)
        self.assertFalse(result["submitted"])
        self.assertFalse(result["clicked"])
        self.assertTrue(calls)
        self.assertTrue(all(method == "GET" for method, _url in calls))
        self.assertNotIn(G4F, [url for _method, url in calls])

    def test_external_senior_link_is_followed_with_get_only(self):
        from playwright.sync_api import sync_playwright

        from app.browser.live_navigation import inspect_in_page

        linkedin_html = (
            "<html><head><title>G4F</title></head><body>"
            "<p>Candidatura externa</p>"
            f'<a href="{G4F}">site da empresa</a>'
            "</body></html>"
        )
        senior_html = (
            "<html><head><title>Vaga externa</title></head>"
            "<body><h1>Assistente Administrativo</h1><p>Empresa Exemplo</p></body></html>"
        )
        routes = {
            LINKEDIN: (200, "", linkedin_html),
            G4F: (200, "", senior_html),
        }
        with sync_playwright() as playwright:
            browser, page, calls = self._page(playwright, routes)
            try:
                result = inspect_in_page(page, LINKEDIN)
            finally:
                browser.close()

        self.assertEqual(result["action"], "linkedin_external")
        self.assertTrue(result["followed_external"])
        self.assertEqual(result["landed_portal"], "senior")
        self.assertFalse(result["submitted"])
        self.assertFalse(result["clicked"])
        self.assertEqual([url for _method, url in calls], [LINKEDIN, G4F])

    def test_easy_apply_stays_on_the_job_page(self):
        from playwright.sync_api import sync_playwright

        from app.browser.live_navigation import inspect_in_page

        html = (
            "<html><head><title>Easy</title></head>"
            "<body><button>Easy Apply</button></body></html>"
        )
        routes = {LINKEDIN: (200, "", html)}
        with sync_playwright() as playwright:
            browser, page, calls = self._page(playwright, routes)
            try:
                result = inspect_in_page(page, LINKEDIN)
            finally:
                browser.close()

        self.assertEqual(result["action"], "linkedin_easy_apply")
        self.assertEqual(result["final_url"], LINKEDIN)
        self.assertFalse(result["followed_external"])
        self.assertFalse(result["submitted"])
        self.assertEqual([url for _method, url in calls], [LINKEDIN])


if __name__ == "__main__":
    unittest.main()
