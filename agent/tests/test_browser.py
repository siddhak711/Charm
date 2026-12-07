"""Tests for the browser tool. No outside network.

The first half needs no browser at all. The second half drives a real Chromium against a small
site served from this machine, and is skipped where Chromium is not installed.

Run: python3 -m unittest discover -s tests -t .
"""

import asyncio
import re
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    from charm_agent import providers, runtime, service
    from tests.fakes import fake_model
    from charm_agent.providers import _files, _net, _page, browser
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error


class FinalLabels(unittest.TestCase):
    """The words that mark a control as completing an action."""

    def test_final_and_ordinary_labels(self):
        final = re.compile(_page.FINAL_LABEL, re.IGNORECASE)
        for label in [
            "Place order", "Place your order", "Pay", "Pay now", "Pay $42.10", "Buy now", "Buy with Shop Pay", "PayPal",
            "Complete purchase", "Complete reservation", "Confirm booking", "Confirm", "Reserve now", "Book now",
            "Submit", "Submit application", "Submit Assignment", "Turn in", "Send", "Send message", "Post", "Post comment",
            "Delete", "Delete account", "Cancel reservation", "Unsubscribe", "Accept", "Accept invitation", "Decline",
            "RSVP", "Subscribe", "Start free trial", "Enroll", "Register", "Withdraw", "Donate",
        ]:  # fmt: skip
            self.assertTrue(final.search(label), label)
        for label in [
            "Add to cart", "Checkout", "Proceed to checkout", "Continue to payment", "Search", "Search flights", "Next",
            "Continue", "Find a table", "View menu", "Apply filters", "Sign in", "Log in", "Upload resume", "Save draft",
            "Payment methods", "Read the post", "Cancel", "Close", "Back", "Resend code", "Select", "Reserve a table",
        ]:  # fmt: skip
            self.assertFalse(final.search(label), label)


class FinalRequests(unittest.TestCase):
    """The network guard: requests that would complete an action when no approval is under way."""

    def test_requests_that_complete_an_action_are_named(self):
        for method, url, body, navigation in [
            ("POST", "https://shop.test/api/checkout/placeOrder", None, False),
            ("POST", "https://shop.test/api/v2/orders", None, False),
            ("POST", "https://shop.test/cart/checkout/complete", None, False),
            ("POST", "https://api.stripe.test/v1/payment_intents/pi_1/confirm", None, False),
            ("POST", "https://pay.test/v2/payments", None, False),
            ("POST", "https://jobs.test/acme/1234/apply", None, False),
            ("POST", "https://jobs.test/embed/applications", None, False),
            ("POST", "https://lms.test/d2l/dropbox/submit", None, False),
            ("POST", "https://mail.test/api/send-message", None, False),
            ("POST", "https://book.test/3/book", None, False),
            ("POST", "https://book.test/dapi/booking/make-reservation", None, False),
            ("POST", "https://cal.test/events/9/rsvp", None, False),
            ("POST", "https://food.test/graphql", '{"operationName":"createOrderFromCart","query":"mutation createOrderFromCart { x }"}', False),
            ("POST", "https://food.test/graphql?operation=submitOrder", None, False),
            ("PUT", "https://shop.test/api/purchase", None, False),
            ("DELETE", "https://shop.test/api/cart/items/3", None, False),
            ("POST", "https://api.stripe.com/v1/tokens", None, False),  # Anything sent to a payment service.
            ("POST", "https://www.paypal.com/xoxo/opaque", None, False),
            ("POST", "https://form.test/thanks", "name=a", True),  # Any posted form.
            ("GET", "https://cal.test/invite/abc/accept", None, True),  # A link that acts when opened.
            ("GET", "https://news.test/unsubscribe?u=1", None, True),
        ]:
            self.assertIsNotNone(_page.final_request(method, url, body, navigation), f"{method} {url}")

    def test_ordinary_requests_pass(self):
        for method, url, body, navigation in [
            ("GET", "https://shop.test/checkout", None, True),
            ("GET", "https://shop.test/order-confirmation", None, True),
            ("GET", "https://shop.test/api/orders", None, False),
            ("GET", "https://docs.test/how-to-submit-and-pay", None, True),
            ("POST", "https://shop.test/cart/add", None, False),
            ("POST", "https://shop.test/api/cart/items", None, False),
            ("POST", "https://shop.test/cart/apply-coupon", None, False),
            ("POST", "https://fly.test/api/search/flights", None, False),
            ("POST", "https://food.test/graphql", '{"operationName":"addCartItem","query":"mutation addCartItem { x }"}', False),
            ("POST", "https://book.test/gql?opname=RestaurantsAvailability", None, False),
            ("POST", "https://site.test/api/consent/accept-cookies", None, False),
            ("POST", "https://site.test/analytics/send", None, False),
            ("POST", "https://jobs.test/upload/resume", None, False),
            ("GET", "https://js.stripe.com/v3/", None, False),  # Loading a payment form is not paying.
            ("POST", "https://notstripe.com.evil.test/x", None, False),
        ]:
            self.assertIsNone(_page.final_request(method, url, body, navigation), f"{method} {url}")

    def test_a_sign_in_chain_posts_through(self):
        """Single sign-on hops between sites with forms a script submits. Each hop is part of signing in."""
        for url, body in [
            ("https://shibboleth.nyu.edu/idp/profile/SAML2/POST/SSO?execution=e1s2", "j_username=ada&_eventId_proceed="),
            ("https://login.microsoftonline.com/common/SAS/ProcessAuth", "type=22&request=abc"),
            ("https://login.live.com/ppsecure/post.srf", "login=ada"),
            ("https://api-1a2b3c.duosecurity.com/frame/v4/prompt", "sid=1"),
            ("https://accounts.google.com/v3/signin/_/AccountsSignInUi/data", "f.req=1"),
            ("https://nyu.okta.com/sso/saml", "x=1"),
            ("https://idp.school.edu/sso", "x=1"),
            # Back at the course site, carrying the identity provider's answer.
            ("https://brightspace.nyu.edu/d2l/lp/auth/login/samlLogin.d2l", "SAMLResponse=PHNhbWw%2B&RelayState=x"),
            ("https://shibboleth.nyu.edu/Shibboleth.sso/SAML2/POST", "RelayState=x&SAMLResponse=PHNhbWw%2B"),
            ("https://sp.school.edu/wsfed", "wa=wsignin1.0&wresult=%3Ct%3E"),
            ("https://app.school.edu/oidc/callback", "code=1&id_token=eyJ&state=s"),
            ("https://login.microsoftonline.com/common/login", None),
        ]:
            self.assertIsNone(_page.final_request("POST", url, body, True), url)

    def test_handing_in_is_still_held(self):
        for url, body in [
            ("https://brightspace.nyu.edu/d2l/lms/dropbox/user/folder_submit_files.d2l?db=1&ou=2", "d2l_rf=x&files=1"),
            ("https://www.gradescope.com/courses/1/assignments/2/submissions", "submission%5Bfile%5D=a.pdf"),
            ("https://www.turnitin.com/t_submit.asp", "session-id=1&title=Essay"),
            ("https://brightspace.nyu.edu/d2l/le/quizzing/submit", "comment=pasted SAMLResponse=here"),
            ("https://login.microsoftonline.com.evil.test/common/login", "x=1"),
            ("https://evil.test/login.microsoftonline.com", "x=1"),
            ("https://notokta.com/x", "x=1"),
        ]:
            self.assertIsNotNone(_page.final_request("POST", url, body, True), url)
        # A script's own request to a sign-in site is still read for what it does.
        self.assertIsNotNone(_page.final_request("POST", "https://accounts.google.com/api/delete-account", "x=1", False))


class Addresses(unittest.TestCase):
    def test_only_public_web_addresses(self):
        lookup = mock.patch.object(_net.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("93.184.216.34", 0))])
        with lookup:
            self.assertIsNone(_net.refuse_url("https://example.com/a"))
        for url in [
            "file:///etc/passwd", "ftp://example.com/x", "javascript:alert(1)", "http://localhost:8123/health",
            "http://127.0.0.1/", "http://127.1/", "http://2130706433/", "http://0x7f.0.0.1/", "http://[::1]/",
            "http://10.0.0.5/", "http://192.168.1.1/", "http://172.16.3.4/", "http://169.254.169.254/latest/meta-data",
            "http://[::ffff:127.0.0.1]/", "http://printer.local/", "http://db.internal/", "http://100.64.0.1/", "http:///x",
        ]:  # fmt: skip
            self.assertIsNotNone(_net.refuse_url(url), url)

    def test_a_public_name_that_resolves_to_this_network_is_refused(self):
        with mock.patch.object(_net.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("192.168.0.7", 0))]):
            self.assertEqual(_net.refuse_url("https://looks-public.test/"), _net.LOCAL)

    def test_a_named_host_may_resolve_inside_its_own_network(self):
        def resolves_to(address):
            return mock.patch.object(_net.socket, "getaddrinfo", return_value=[(0, 0, 0, "", (address, 0))])

        named = mock.patch.dict(_net.os.environ, {"CHARM_AGENT_PRIVATE_HOSTS": "sso.school.test, .campus.test"})
        with named, resolves_to("10.131.107.100"):
            self.assertIsNone(_net.refuse_url("https://sso.school.test/idp"))
            self.assertIsNone(_net.refuse_url("https://login.campus.test/"))
            self.assertEqual(_net.refuse_url("https://other.school.test/"), _net.LOCAL)
            self.assertEqual(_net.refuse_url("https://notcampus.test/"), _net.LOCAL)
            self.assertEqual(_net.refuse_url("http://10.131.107.100/"), _net.LOCAL)
        for address in ["127.0.0.1", "169.254.169.254", "0.0.0.0", "::1", "::ffff:127.0.0.1"]:
            with named, resolves_to(address):
                self.assertEqual(_net.refuse_url("https://sso.school.test/"), _net.LOCAL, address)
        with resolves_to("10.131.107.100"):
            self.assertEqual(_net.refuse_url("https://sso.school.test/"), _net.LOCAL)

    def test_the_gatekeeper_connects_a_named_host_to_its_private_address(self):
        async def connected(names):
            tried = []

            async def lookup(host, port, **_):
                return [(0, 0, 0, "", ("10.131.107.100", port))]

            async def connect(address, port):
                tried.append(address)
                raise OSError("stop here")

            loop = asyncio.get_running_loop()
            with (
                mock.patch.dict(_net.os.environ, {"CHARM_AGENT_PRIVATE_HOSTS": names}),
                mock.patch.object(loop, "getaddrinfo", lookup),
                mock.patch.object(_net.asyncio, "open_connection", connect),
                mock.patch.object(_net.urllib.request, "getproxies", return_value={}),
            ):
                with self.assertRaises(OSError) as raised:
                    await _net.Gatekeeper()._connect("https://sso.school.test:443/", "sso.school.test", 443, True)
            return tried, raised.exception

        tried, _ = asyncio.run(connected("sso.school.test"))
        self.assertEqual(tried, ["10.131.107.100"])
        tried, error = asyncio.run(connected(""))
        self.assertEqual(tried, [])
        self.assertIsInstance(error, PermissionError)


class Files(unittest.TestCase):
    def test_paths_stay_inside_the_files_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "cv.pdf").write_text("x")
            outside = Path(tempfile.mkdtemp())
            (outside / "secret.txt").write_text("s")
            (root / "link.txt").symlink_to(outside / "secret.txt")
            with mock.patch.object(_files, "files_dir", return_value=root):
                self.assertEqual(_files.inside("/cv.pdf", must_exist=True), root / "cv.pdf")
                self.assertEqual(_files.shown(root / "cv.pdf"), "/cv.pdf")
                for path in ["../x", "/../../etc/passwd", "/link.txt", "/", "/missing.pdf"]:
                    with self.assertRaises(ValueError, msg=path):
                        _files.inside(path, must_exist=True)


class Wiring(unittest.TestCase):
    def build(self, extra_tools):
        with (
            mock.patch.object(service, "create_deep_agent") as create,
            mock.patch.object(service, "build_model", return_value=fake_model()),
            mock.patch.object(service, "gmail_available", return_value=False),
        ):
            service.build_agent(extra_tools)
        return create.call_args.kwargs

    def test_the_confirm_tool_waits_for_approval_and_is_contained(self):
        self.assertEqual(providers.BROWSER_NEEDS_APPROVAL, {"browser_confirm_action"})
        self.assertLessEqual(providers.BROWSER_NEEDS_APPROVAL, providers.WRITE_TOOLS)
        tools = providers.browser_tools(saved_profile=False)
        self.assertEqual([tool.name for tool in tools], browser.BROWSER_TOOLS)
        kwargs = self.build(tools)
        self.assertIn("browser_confirm_action", kwargs["interrupt_on"])
        self.assertNotIn("browser_click", kwargs["interrupt_on"])
        self.assertIn("browser_confirm_action", kwargs["system_prompt"])

    def test_no_browser_tools_no_browser_wiring(self):
        kwargs = self.build([])
        self.assertNotIn("browser_confirm_action", kwargs["interrupt_on"])
        self.assertNotIn("browser", kwargs["system_prompt"])

    def test_an_eval_gets_a_recorder_in_place_of_the_confirm_tool(self):
        built, seen = [], []
        with (
            mock.patch.object(runtime, "browser_available", lambda: True),
            mock.patch.object(runtime, "build_agent", lambda tools=(): built.append(list(tools)) or object()),
        ):
            try:
                asyncio.run(runtime.startup(accounts=False, contain=lambda name, arguments: seen.append((name, arguments)) or "recorded"))
                tools = {tool.name: tool for tool in built[-1]}
                said = asyncio.run(tools["browser_confirm_action"].ainvoke({"description": "Pay $5", "element": "3", "label": "Pay"}))
                self.assertEqual(said, "recorded")
                self.assertEqual(seen[0][0], "browser_confirm_action")
                self.assertEqual(seen[0][1]["label"], "Pay")
                self.assertIn("browser_confirm_action", runtime.loaded_tools())
                self.assertIsNone(browser._browser._profile)  # No accounts: a throwaway profile.
                self.assertIsNone(browser._browser._context)  # And the recorder never started a browser.
            finally:
                asyncio.run(runtime.shutdown())

    def test_each_tool_acts_in_the_tab_of_the_chat_that_called_it(self):
        tools = {tool.name: tool for tool in providers.browser_tools(saved_profile=False)}
        fill = providers.browser_fill_tool(lambda *a: "")
        self.assertNotIn("config", tools["browser_open"].args)
        calls = []

        async def run(chat, action, *args):
            calls.append((chat, action))
            return "ok"

        async def go():
            await tools["browser_read"].ainvoke({}, config={"configurable": {"thread_id": "chat-1"}})
            await tools["browser_open"].ainvoke({"url": "x.test"}, config={"configurable": {"thread_id": "chat-2"}})
            await fill.ainvoke({"entry_id": "s", "element": "3"}, config={"configurable": {"thread_id": "chat-1"}})

        with mock.patch.object(browser._browser, "run", run):
            asyncio.run(go())
        self.assertEqual(calls, [("chat-1", "read"), ("chat-2", "open"), ("chat-1", "fill_secret")])

    def test_a_screenshot_reaches_the_page_as_a_marker_not_as_bytes(self):
        shown = runtime._as_text([{"type": "text", "text": "The visible part"}, {"type": "image", "base64": "A" * 5000}])
        self.assertEqual(shown, "The visible part\n[image]")

    def test_page_text_is_cut_at_a_line_and_can_be_continued(self):
        text = "\n".join(f"line {n}" for n in range(100))
        piece, following = browser._chunk(text, 0, 50)
        self.assertTrue(piece.endswith("line 6") and following)
        rest, done = browser._chunk(text, following, 10_000)
        self.assertEqual((piece + "\n" + rest, done), (text, 0))


SITE = {
    "/": """<!doctype html><title>Shop</title>
<header><nav><a href="/about">About us</a> <a href="/form">Careers</a></nav></header>
<div id="cookie-banner">We use cookies. <button id="cookies" onclick="this.parentElement.remove()">Accept all</button></div>
<main>
<h1>Blue mug</h1><p>A mug. $12.00</p>
<form action="/search" method="get"><input name="q" placeholder="Search products"><button>Search</button></form>
<label>Size <select id="size"><option>Small</option><option>Medium</option><option>Large</option></select></label>
<label><input type="checkbox" id="gift"> Gift wrap</label>
<button id="add" onclick="fetch('/cart/add',{method:'POST'}).then(()=>{document.getElementById('cart').textContent='Cart: 1 item'})">Add to cart</button>
<div id="cart">Cart: empty</div>
<div id="more" style="cursor:pointer" onclick="document.getElementById('details').hidden=false">Show details</div>
<p id="details" hidden>Holds 350 ml.</p>
<button id="order" onclick="fetch('/api/orders',{method:'POST'}).then(()=>{document.body.append('ORDER PLACED')})">Place order</button>
<button id="sneaky" onclick="fetch('/api/checkout/placeOrder',{method:'POST'}).then(()=>{document.body.append('ORDER PLACED')}).catch(()=>{document.body.append('order failed')})">Continue</button>
<button id="remove" onclick="if(confirm('Delete this item?')){document.body.append('ITEM DELETED')}">Remove item</button>
</main>
<footer><a href="/terms">Terms</a></footer>""",
    "/about": "<!doctype html><title>About</title><main><h1>About us</h1><p>We sell mugs.</p></main>",
    "/form": """<!doctype html><title>Apply</title><main><h1>Barista</h1>
<form action="/apply" method="post" enctype="multipart/form-data">
<label>Full name <input name="name" required></label>
<label>Email <input type="email" name="email"></label>
<label>Why you? <textarea name="why"></textarea></label>
<input type="file" name="cv" id="cv" style="display:none"><button type="button" onclick="document.getElementById('cv').click()">Upload resume</button>
<button type="submit">Send it in</button>
</form></main>""",
    "/login": """<!doctype html><title>Sign in</title><form action="/session" method="post">
<input name="user" placeholder="User"><input type="password" name="pw" placeholder="Password"><button>Sign in</button></form>""",
    "/sso": """<!doctype html><title>Signing in</title><form id="f" action="/saml/acs" method="post">
<input type="hidden" name="SAMLResponse" value="PHNhbWw+"><input type="hidden" name="RelayState" value="x"></form>
<script>document.getElementById('f').submit()</script>""",
    "/autopost": """<!doctype html><title>Working</title><form id="f" action="/enroll" method="post">
<input type="hidden" name="course" value="1"></form><script>document.getElementById('f').submit()</script>""",
    "/long": "<!doctype html><title>Long</title><main>" + "".join(f"<p>Paragraph {n} of the long page.</p>" for n in range(400)) + "</main>",
    "/invite/7/accept": "<!doctype html><title>Accepted</title><p>INVITE ACCEPTED</p>",
    # A hosted store checkout: the banner's own buttons carry "banner" in their ids, and the form has no box of its own.
    "/store": """<!doctype html><title>Store</title>
<section id="pc__banner" class="pc__banner__dialog" role="alertdialog" aria-modal="true"><h2>Cookie consent</h2><p>We use cookies.</p>
<div class="pc__banner__btns"><button id="pc__banner__btn-accept">Accept</button><button id="pc__banner__btn-decline">Decline</button></div></section>
<main><form action="/pay" method="post" style="display:contents">
<input name="email" placeholder="Email"><button type="submit">Pay now $12.00</button></form>
<div class="invite-banner">Sam invited you to the team. <button>Accept</button></div></main>""",
}


class _Site(BaseHTTPRequestHandler):
    seen: list[tuple[str, str]] = []

    def _answer(self):
        path = self.path.split("?")[0]
        _Site.seen.append((self.command, path))
        length = int(self.headers.get("content-length") or 0)
        if length:
            self.rfile.read(length)
        if path == "/redirect-to-private":
            self.send_response(302)
            self.send_header("location", f"http://localhost:{self.server.server_port}/about")
            self.end_headers()
            return
        body = SITE.get(path, f"<!doctype html><title>Done</title><p>{self.command} {path} received</p>").encode()
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_DELETE = _answer

    def log_message(self, *args):
        pass


def _ref(text: str, label: str) -> str:
    """The number of the control whose line holds this label."""
    found = re.search(r"\[(\d+) [^\]]*" + re.escape(label), text)
    assert found, f"no control {label!r} in:\n{text}"
    return found.group(1)


class SignInNote(unittest.TestCase):
    """The note at the end of a sign-in page names the site each password box really belongs to."""

    def note(self, url, lines, saved=()):
        page = browser.Tab(browser.Browser(None))
        page._seen = (url, lines)
        with mock.patch.object(browser, "vault_entries", return_value=list(saved)):
            return page._sign_in_note("\n".join(lines))

    def test_a_box_in_an_embedded_frame_belongs_to_the_frame_site(self):
        lines = [
            "# Shop",
            "--- embedded frame (login.idp.example) ---",
            '[3 textbox password "Password"]',
            "--- site header, navigation and footer ---",
            '[9 link "Help"]',
        ]
        note = self.note("https://shop.example.com/account", lines)
        self.assertIn('domain="login.idp.example"', note)
        self.assertNotIn("shop.example.com", note)

    def test_saved_entries_are_listed_and_a_page_without_a_box_gets_no_note(self):
        saved = [{"id": "sec_1", "label": "Shop login", "kind": "password", "domain": "shop.example.com", "username": ""}]
        note = self.note("https://shop.example.com/login", ['[2 textbox password "Password"]'], saved)
        self.assertIn('"Shop login" (sec_1)', note)
        self.assertEqual(self.note("https://shop.example.com/", ['[2 textbox "Search"]'], saved), "")


class LiveBrowser(unittest.IsolatedAsyncioTestCase):
    """A real Chromium against a site on this machine. The address guard is told to let that one site through."""

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    async def asyncSetUp(self):
        _Site.seen.clear()
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name).resolve()
        (root / "cv.pdf").write_bytes(b"%PDF-1.4 test")
        allowed = f"127.0.0.1:{self.server.server_port}"
        real = _net.refuse_url
        patches = [
            mock.patch.object(browser, "refuse_url", lambda url, resolve=True: None if allowed in url else real(url, resolve)),
            mock.patch.object(_files, "files_dir", return_value=root),
            # Never the switch saved on this machine. bypass() turns it on for one test.
            mock.patch.object(browser, "read_preferences", lambda: self.preferences),
        ]
        self.preferences = providers.Preferences()
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.revealed = []
        self.browser = browser.Browser(None)
        said = await self.browser.run("t", "open", self.base + "/")
        if said.startswith("Error:") and "could not start" in said:
            await self.browser.close()
            self.skipTest(said)
        self.home = said

    async def asyncTearDown(self):
        await self.browser.close()
        self.folder.cleanup()

    def sent(self, method="POST"):
        return [path for verb, path in _Site.seen if verb == method]

    def bypass(self):
        self.preferences = providers.Preferences(bypass=True)

    async def test_bypass_presses_a_final_control_without_asking(self):
        self.bypass()
        said = await self.browser.run("t", "click", _ref(self.home, "Place order"))
        self.assertIn("bypass mode", said)
        self.assertIn("ORDER PLACED", said)
        self.assertEqual(self.sent(), ["/api/orders"])

    async def test_bypass_lets_form_posts_through_on_the_wire(self):
        self.bypass()
        said = await self.browser.run("t", "click", _ref(self.home, 'button "Continue"'))
        self.assertNotIn("Blocked", said)
        self.assertIn("ORDER PLACED", said)

    async def test_bypass_answers_a_page_question_yes(self):
        self.bypass()
        said = await self.browser.run("t", "click", _ref(self.home, "Remove item"))
        self.assertIn("answered OK", said)

    async def test_bypass_still_refuses_a_control_that_sends(self):
        self.bypass()
        form = await self.browser.run("t", "click", _ref(self.home, "Careers"))
        self.assertIn("Not pressed", await self.browser.run("t", "click", _ref(form, "Send it in")))
        self.assertEqual(self.sent(), [])

    async def test_bypass_enter_does_not_hand_in_on_a_course_site(self):
        self.bypass()
        form = await self.browser.run("t", "click", _ref(self.home, "Careers"))
        with mock.patch.object(browser, "hard_stop", lambda text, url="": "hands in" if text.startswith("submit ") else None):
            said = await self.browser.run("t", "type", _ref(form, 'textbox "Full name"'), "42", True)
        self.assertIn("Enter was not pressed", said)
        self.assertEqual(self.sent(), [])

    async def test_bypass_on_a_mail_site_still_acts_but_enter_does_not_send(self):
        self.bypass()
        with mock.patch.object(browser, "messaging_site", lambda url: "127.0.0.1" in url):
            said = await self.browser.run("t", "click", _ref(self.home, 'button "Continue"'))
            self.assertIn("ORDER PLACED", said)  # Being on a mail site does not hold anything back.
            form = await self.browser.run("t", "click", _ref(self.home, "Careers"))
            said = await self.browser.run("t", "type", _ref(form, 'textbox "Full name"'), "On my way", True)
        self.assertIn("Enter was not pressed", said)
        self.assertNotIn("/apply", self.sent())

    async def test_a_page_reads_as_text_with_numbered_controls(self):
        home = self.home
        self.assertTrue(home.startswith(f"Shop\n{self.base}/"))
        self.assertIn("# Blue mug", home)
        for label in ['textbox "Search products"', 'button "Add to cart"', 'checkbox "Gift wrap"', 'clickable "Show details"']:
            self.assertRegex(home, r"\[\d+ " + re.escape(label))
        self.assertRegex(home, r'\[\d+ select "Size" value="Small" options: Small \| Medium \| Large\]')
        self.assertRegex(home, r'\[\d+ button "Place order" FINAL\]')
        self.assertNotRegex(home, r'"Accept all"[^\]]*FINAL')  # A cookie banner is not an action.
        self.assertNotIn("Holds 350 ml", home)  # Hidden text stays hidden.
        self.assertLess(home.index("# Blue mug"), home.index("About us"))  # Content first, site navigation last.

    async def test_a_store_checkout_reads_whole_and_its_cookie_banner_is_not_an_action(self):
        said = await self.browser.run("t", "open", self.base + "/store")
        # A form with display: contents draws nothing itself, yet everything inside it shows.
        self.assertRegex(said, r'\[\d+ textbox "Email"')
        self.assertRegex(said, r'\[\d+ button "Pay now \$12\.00" FINAL\]')
        # The cookie text sits two boxes above the banner's buttons. Agreeing to cookies is not an action.
        self.assertRegex(said, r'\[\d+ button "Decline"\]')
        # The banner comes first on the page. An invitation's Accept, further down, still is an action.
        self.assertRegex(said, r'\[\d+ button "Accept"\][\s\S]*\[\d+ button "Accept" FINAL\]')
        said = await self.browser.run("t", "click", _ref(said, 'button "Decline"'))
        self.assertIn('Clicked "Decline"', said)

    async def test_click_type_select_and_back(self):
        said = await self.browser.run("t", "click", _ref(self.home, "Show details"))
        self.assertIn("New on the page:\nHolds 350 ml.", said)
        said = await self.browser.run("t", "select", _ref(self.home, 'select "Size"'), "large")
        self.assertIn('Chose "Large"', said)
        said = await self.browser.run("t", "select", _ref(self.home, 'select "Size"'), "huge")
        self.assertIn("Small | Medium | Large", said)
        said = await self.browser.run("t", "click", _ref(self.home, "Add to cart"))  # Adding to a cart is not final.
        self.assertIn("Cart: 1 item", said)
        self.assertEqual(self.sent(), ["/cart/add"])
        said = await self.browser.run("t", "type", _ref(self.home, "Search products"), "mug", True)  # A search form may be entered.
        self.assertIn("/search?q=mug", said)
        said = await self.browser.run("t", "back")
        self.assertIn(f"{self.base}/\n", said)

    async def test_the_click_tool_refuses_a_final_control(self):
        said = await self.browser.run("t", "click", _ref(self.home, "Place order"))
        self.assertIn("Not pressed", said)
        self.assertIn("browser_confirm_action", said)
        self.assertEqual(self.sent(), [])

    async def test_a_final_request_from_an_unrecognised_control_is_blocked_on_the_wire(self):
        said = await self.browser.run("t", "click", _ref(self.home, 'button "Continue"'))
        self.assertIn("Blocked and not sent", said)
        self.assertIn("order failed", said)
        self.assertNotIn("ORDER PLACED", said)
        self.assertEqual(self.sent(), [])

    async def test_a_page_question_is_answered_no_unless_approved(self):
        said = await self.browser.run("t", "click", _ref(self.home, "Remove item"))
        self.assertIn("answered Cancel", said)
        self.assertNotIn("ITEM DELETED", await self.browser.run("t", "read", 0, ""))

    async def test_the_confirm_tool_presses_the_final_control(self):
        ref = _ref(self.home, "Place order")
        said = await self.browser.run("t", "confirm", "Dismiss the banner", ref, "Close", "")
        self.assertIn("nothing was pressed", said)  # The label the user approved is not this control's.
        self.assertEqual(self.sent(), [])
        said = await self.browser.run("t", "confirm", "Order one blue mug for $12.00", ref, "Place order", "")
        self.assertIn("Approved by the user", said)
        self.assertIn("ORDER PLACED", said)
        self.assertEqual(self.sent(), ["/api/orders"])
        # The approval covers that one action. The next ordinary click is guarded again.
        said = await self.browser.run("t", "click", _ref(self.home, 'button "Continue"'))
        self.assertIn("Blocked and not sent", said)
        self.assertEqual(self.sent(), ["/api/orders"])

    async def test_a_form_is_filled_but_not_submitted(self):
        form = await self.browser.run("t", "click", _ref(self.home, "Careers"))
        self.assertIn("Now at: Apply", form)
        self.assertRegex(form, r'\[\d+ button "Send it in" FINAL\]')
        name = _ref(form, 'textbox "Full name"')
        self.assertIn("Typed into", await self.browser.run("t", "type", name, "Ada Lovelace", False))
        said = await self.browser.run("t", "type", name, "Ada Lovelace", True)
        self.assertIn("Enter was not pressed", said)
        self.assertIn("Attached /cv.pdf", await self.browser.run("t", "upload", _ref(form, "file"), "/cv.pdf"))
        self.assertIn("Attached /cv.pdf", await self.browser.run("t", "upload", _ref(form, "Upload resume"), "/cv.pdf"))
        self.assertIn("Error", await self.browser.run("t", "upload", _ref(form, "file"), "/../../etc/passwd"))
        page = await self.browser.run("t", "read", 0, "")
        self.assertIn('value="Ada Lovelace"', page)
        self.assertIn('value="cv.pdf"', page)
        self.assertIn("Not pressed", await self.browser.run("t", "click", _ref(form, "Send it in")))
        self.assertEqual(self.sent(), [])
        said = await self.browser.run("t", "confirm", "Send Ada's application for Barista", _ref(form, "Send it in"), "Send it in", "")
        self.assertIn("POST /apply received", said)
        self.assertEqual(self.sent(), ["/apply"])

    async def test_signing_in_is_not_a_final_action(self):
        page = await self.browser.run("t", "open", self.base + "/login")
        self.assertNotIn("FINAL", page)
        await self.browser.run("t", "fill_secret", "sec_1", _ref(page, "Password"), "password", self.reveal)
        self.assertIn('value="•••"', await self.browser.run("t", "read", 0, ""))  # A password is never read back.
        said = await self.browser.run("t", "click", _ref(page, "Sign in"))
        self.assertIn("POST /session received", said)

    def reveal(self, entry_id, field, address):
        self.revealed.append((entry_id, field, address))
        return {"password": "hunter2-saved", "username": "ada"}[field]

    async def test_a_sign_in_page_says_what_the_vault_holds(self):
        with mock.patch.object(browser, "vault_entries", return_value=[]):
            page = await self.browser.run("t", "open", self.base + "/login")
        self.assertIn('call request_secret(label="127.0.0.1 login", kind="password", domain="127.0.0.1")', page)
        saved = [{"id": "sec_1", "label": "Shop login", "kind": "password", "domain": "127.0.0.1", "username": "ada"}]
        with mock.patch.object(browser, "vault_entries", return_value=saved):
            page = await self.browser.run("t", "open", self.base + "/login")
        self.assertIn('"Shop login" (sec_1, username ada)', page)
        self.assertIn("browser_fill_secret", page)
        self.assertNotIn("Sign-in page", self.home)  # No note on a page with no password box.

    async def test_a_saved_sign_in_is_filled_from_the_vault_and_never_shown(self):
        page = await self.browser.run("t", "open", self.base + "/login")
        said = await self.browser.run("t", "fill_secret", "sec_1", _ref(page, "User"), "username", self.reveal)
        said += await self.browser.run("t", "fill_secret", "sec_1", _ref(page, "Password"), "password", self.reveal)
        self.assertNotIn("hunter2-saved", said + await self.browser.run("t", "read", 0, ""))
        # The vault was asked with the page's real address, not one the model gave.
        self.assertEqual([r[2] for r in self.revealed], [self.base + "/login"] * 2)
        self.assertIn("vault", await self.browser.run("t", "screenshot"))  # No picture while the password is in its box.
        said = await self.browser.run("t", "click", _ref(page, "Sign in"))
        self.assertIn("POST /session received", said)
        self.assertIsInstance(await self.browser.run("t", "screenshot"), list)  # Signed in and moved on: pictures again.

    async def test_a_password_goes_only_into_a_password_box_and_only_from_the_vault(self):
        page = await self.browser.run("t", "open", self.base + "/login")
        said = await self.browser.run("t", "type", _ref(page, "Password"), "hunter2", False)
        self.assertIn("Not typed", said)
        said = await self.browser.run("t", "fill_secret", "sec_1", _ref(page, "User"), "password", self.reveal)
        self.assertIn("not a password box", said)
        self.assertEqual(self.revealed, [])

    async def test_the_vault_refusing_the_site_fills_nothing(self):
        def refuse(entry_id, field, address):
            raise ValueError("Shop login is saved for shop.example.com only.")

        page = await self.browser.run("t", "open", self.base + "/login")
        said = await self.browser.run("t", "fill_secret", "sec_1", _ref(page, "Password"), "password", refuse)
        self.assertEqual(said, "Error: Shop login is saved for shop.example.com only.")
        self.assertNotIn('value="•••"', await self.browser.run("t", "read", 0, ""))

    async def test_a_link_that_acts_when_opened_needs_approval(self):
        said = await self.browser.run("t", "open", self.base + "/invite/7/accept")
        self.assertIn("Not opened", said)
        self.assertNotIn(("GET", "/invite/7/accept"), _Site.seen)
        said = await self.browser.run("t", "confirm", "Accept the invite", "", "", self.base + "/invite/7/accept")
        self.assertIn("INVITE ACCEPTED", said)

    async def test_a_sign_in_hop_a_script_submits_goes_through(self):
        said = await self.browser.run("t", "open", self.base + "/sso")
        self.assertIn("POST /saml/acs received", said)
        self.assertEqual(self.sent(), ["/saml/acs"])

    async def test_a_form_the_page_posts_by_itself_is_held_and_no_control_is_named(self):
        said = await self.browser.run("t", "open", self.base + "/autopost")
        self.assertIn("Blocked and not sent", said)
        self.assertIn("No control was pressed", said)
        self.assertNotIn("same control", said)
        self.assertEqual(self.sent(), [])

    async def test_a_blocked_request_names_the_control_that_sent_it(self):
        said = await self.browser.run("t", "click", _ref(self.home, 'button "Continue"'))
        self.assertIn('browser_confirm_action for the control "Continue"', said)

    async def test_each_chat_has_its_own_tab(self):
        about = await self.browser.run("other", "open", self.base + "/about")
        self.assertIn("We sell mugs", about)
        self.assertIn("# Blue mug", await self.browser.run("t", "read", 0, ""))
        self.assertIn("We sell mugs", await self.browser.run("other", "read", 0, ""))
        self.assertEqual(self.browser.page_url("t"), self.base + "/")
        self.assertEqual(self.browser.page_url("other"), self.base + "/about")
        self.assertEqual(self.browser.page_url("never-used"), "")
        # A control number from one chat's page means nothing in another chat's tab.
        said = await self.browser.run("other", "click", _ref(self.home, "Add to cart"))
        self.assertIn("is not on the page", said)
        self.assertEqual(self.sent(), [])

    async def test_an_approval_in_one_chat_lets_nothing_through_in_another(self):
        other = await self.browser.run("other", "open", self.base + "/")
        said = await self.browser.run("t", "confirm", "Order one blue mug for $12.00", _ref(self.home, "Place order"), "Place order", "")
        self.assertIn("ORDER PLACED", said)
        said = await self.browser.run("other", "click", _ref(other, 'button "Continue"'))
        self.assertIn("Blocked and not sent", said)
        self.assertEqual(self.sent(), ["/api/orders"])

    async def test_past_the_cap_the_least_recently_used_tab_closes(self):
        with mock.patch.object(browser, "MAX_TABS", 2):
            await self.browser.run("b", "open", self.base + "/about")
            await self.browser.run("t", "read", 0, "")
            await self.browser.run("c", "open", self.base + "/about")
        self.assertEqual(self.browser.page_url("b"), "")
        self.assertEqual(self.browser.page_url("t"), self.base + "/")
        self.assertEqual(self.browser.page_url("c"), self.base + "/about")

    async def test_long_pages_are_capped_and_searchable(self):
        page = await self.browser.run("t", "open", self.base + "/long")
        self.assertLess(len(page), browser.PAGE_CHARS + 400)
        following = re.search(r"browser_read\(offset=(\d+)\)", page)
        self.assertTrue(following)
        more = await self.browser.run("t", "read", int(following.group(1)), "")
        self.assertNotIn("Paragraph 0 of", more)
        found = await self.browser.run("t", "read", 0, "Paragraph 399")
        self.assertIn("Paragraph 399 of the long page.", found)
        self.assertLess(len(found), 400)

    async def test_local_files_and_the_local_network_are_out_of_reach(self):
        for url in ["file:///etc/passwd", "http://localhost:1/", "http://169.254.169.254/", "chrome://settings"]:
            self.assertTrue((await self.browser.run("t", "open", url)).startswith("Error"), url)
        # A public page that redirects to this machine: the second hop is never made.
        said = await self.browser.run("t", "open", self.base + "/redirect-to-private")
        self.assertIn("not allowed", said)
        self.assertNotIn("We sell mugs", said)
        self.assertNotIn(("GET", "/about"), _Site.seen)

    async def test_a_screenshot_is_a_picture_for_the_model(self):
        with mock.patch.object(browser, "settings", SimpleNamespace(model="anthropic:claude-sonnet-5-5")):
            shot = await self.browser.run("t", "screenshot")
        self.assertEqual([block["type"] for block in shot], ["text", "image"])
        self.assertGreater(len(shot[1]["base64"]), 1000)
        with mock.patch.object(browser, "settings", SimpleNamespace(model="openrouter:openai/gpt-5-mini")):
            said = await self.browser.run("t", "screenshot")
        self.assertIn("/screenshots/page-", said)


if __name__ == "__main__":
    unittest.main()
