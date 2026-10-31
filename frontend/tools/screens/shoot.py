"""Screenshots of every page: phone (390 px) and desktop (1440 px), light and dark.

Two ways to run it (see README.md in this folder):

  mock  the built app served by mock_api.py, with example data for every
        state (empty deck, errors, loading...). No database needed.
          python tools/screens/shoot.py --out shots/before

  real  a running app (ng serve + FastAPI) and a real account: the pages
        show the real data, for the report. States that need a special
        server answer (errors, loading, empty) are skipped.
          set KHEDMA_EMAIL=... & set KHEDMA_PASSWORD=...
          python tools/screens/shoot.py --real --base http://localhost:4200 --out shots/real

--only 09,10 keeps the pages whose name starts with one of the prefixes.
--lang fr,en shoots each page in each language (file names end in -fr, -en):
the browser's language for guest pages, the account's language once signed in.
"""
import argparse
import asyncio
import os
import sys
import uuid

from playwright.async_api import async_playwright


async def open_details(p):
    await p.click(".details-btn")
    await p.wait_for_timeout(700)


async def open_why(p):
    await p.click(".why")
    await p.wait_for_timeout(700)


async def open_filters(p):
    await p.click(".filters__open")
    await p.wait_for_timeout(700)


async def bad_sign_in(p):
    # A new unknown address each time: the API throttles 5 failures per address
    # per 15 minutes, and one run fails 4 times per language.
    await p.fill("input[type=email]", f"nobody-{uuid.uuid4().hex[:8]}@example.com")
    await p.fill("input[type=password]", "wrongpass1")
    await p.keyboard.press("Enter")
    await p.wait_for_timeout(600)


async def account_menu(p):
    await p.click(".account")
    await p.wait_for_timeout(500)


async def go_offline(p):
    await p.context.set_offline(True)
    await p.evaluate("window.dispatchEvent(new Event('offline'))")
    await p.wait_for_timeout(500)


# name, mock scenario (mock_api.py), url, action, wait (ms), shown in --real mode
PAGES = [
    ("01-home-guest", "guest", "/", None, 600, True),
    ("02-home-signed", "cand", "/", None, 600, True),
    ("03-sign-in", "guest", "/sign-in", None, 600, True),
    ("04-sign-in-error", "guest", "/sign-in", bad_sign_in, 600, True),
    ("05-sign-up", "guest", "/sign-up", None, 600, True),
    ("06-upload-empty", "nocv", "/upload", None, 600, False),
    ("07-upload-processing", "processing", "/upload", None, 1200, False),
    ("08-profile", "cand", "/profile", None, 1200, True),
    ("09-matches", "cand", "/matches", None, 1500, True),
    ("10-matches-details", "cand", "/matches", open_details, 1500, True),
    ("10b-matches-why", "cand", "/matches", open_why, 1500, True),
    ("11-matches-filters", "cand", "/matches", open_filters, 1500, True),
    ("12-matches-empty", "empty", "/matches", None, 1200, False),
    ("13-matches-error", "error", "/matches", None, 1200, False),
    ("14-matches-loading", "slow", "/matches", None, 1200, False),
    ("15-saved", "cand", "/saved", None, 1200, True),
    ("16-saved-empty", "empty", "/saved", None, 900, False),
    ("17-saved-error", "error", "/saved", None, 900, False),
    ("18-account-menu", "admin", "/matches", account_menu, 1500, True),
    ("19-lab-overview", "admin", "/admin", None, 1200, True),
    ("20-lab-compare", "admin", "/admin/compare", None, 1200, True),
    ("21-lab-reactions", "admin", "/admin/reactions", None, 1200, True),
    ("22-lab-catalogue", "admin", "/admin/catalogue", None, 1200, True),
    ("23-matches-nocv", "nocv", "/matches", None, 900, False),
    ("24-profile-loading", "slow", "/profile", None, 900, False),
    ("25-offline", "cand", "/matches", go_offline, 1200, True),
]

SIZES = {"phone": dict(width=390, height=844), "desk": dict(width=1440, height=900)}


async def shot(browser, args, page_def, size, scheme, errors, storage, lang):
    name, scn, url, action, wait, _ = page_def
    guest = scn == "guest"
    headers = None if args.real else {"X-Mock": scn, **({"X-Lang": lang} if lang else {})}
    ctx = await browser.new_context(
        viewport=SIZES[size], color_scheme=scheme, device_scale_factor=args.scale,
        is_mobile=size == "phone", has_touch=size == "phone",
        locale={"fr": "fr-FR", "en": "en-GB"}.get(lang, "en-US"),
        extra_http_headers=headers,
        storage_state=None if (guest or not args.real) else storage,
    )
    page = await ctx.new_page()
    page.on("console", lambda m: m.type == "error" and errors.append(f"{name}/{size}: {m.text[:160]}"))
    page.on("pageerror", lambda e: errors.append(f"{name}/{size} PAGEERROR: {str(e)[:160]}"))
    if url == "/admin/compare" and args.compare_cv:
        url += f"?cv={args.compare_cv}"
    await page.goto(args.base + url, wait_until="load")
    await page.wait_for_timeout(wait)
    # Data still loading (Compare ranks the CV twice): wait for it, up to 30 s,
    # except in the "slow" scenario, whose point is to show the loading state.
    if scn != "slow":
        try:
            await page.wait_for_function("!document.querySelector('[aria-busy=\"true\"]')", timeout=30000)
            await page.wait_for_timeout(300)
        except Exception:
            errors.append(f"{name}/{size}: still loading after 30 s")
    if action:
        try:
            await action(page)
        except Exception as e:  # a missing button is reported, the shot is still taken
            errors.append(f"{name}/{size}: action failed {e!s:.120}")
    suffix = f"-{lang}" if lang else ""
    await page.screenshot(path=os.path.join(args.out, f"{name}--{size}-{scheme}{suffix}.png"), full_page=True)
    await ctx.close()


async def set_account_language(browser, args, storage, lang):
    """Real mode: the account's language decides the pages once signed in (PATCH /auth/me)."""
    ctx = await browser.new_context(storage_state=storage)
    res = await ctx.request.patch(f"{args.base}/api/auth/me", data={"language": lang})
    await ctx.close()
    if not res.ok:
        sys.exit(f"Could not set the account language: HTTP {res.status}")


async def sign_in(browser, args):
    """Real mode: sign in once and reuse the session cookie in every context."""
    email, password = os.environ.get("KHEDMA_EMAIL"), os.environ.get("KHEDMA_PASSWORD")
    if not email or not password:
        sys.exit("Set KHEDMA_EMAIL and KHEDMA_PASSWORD for --real.")
    ctx = await browser.new_context()
    res = await ctx.request.post(f"{args.base}/api/auth/login", data={"email": email, "password": password})
    if not res.ok:
        sys.exit(f"Sign-in failed: HTTP {res.status}")
    state = await ctx.storage_state()
    await ctx.close()
    return state


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--base", default="http://127.0.0.1:4300")
    ap.add_argument("--real", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--scale", type=float, default=1)
    ap.add_argument("--compare-cv", default="", help="candidate id shown on the Compare page (default: the first test CV)")
    ap.add_argument("--lang", default="", help="fr, en or fr,en; default: the browser's English, no suffix")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    only = [o for o in args.only.split(",") if o]
    langs = [lang for lang in args.lang.split(",") if lang] or [None]
    if any(lang not in (None, "fr", "en") for lang in langs):
        sys.exit("--lang takes fr, en or fr,en")

    errors = []
    async with async_playwright() as pw:
        exe = os.environ.get("PW_CHROMIUM")  # optional: a Chromium already on disk
        browser = await pw.chromium.launch(executable_path=exe) if exe else await pw.chromium.launch()
        storage = await sign_in(browser, args) if args.real else None
        for lang in langs:
            if args.real and lang:
                await set_account_language(browser, args, storage, lang)
            for page_def in PAGES:
                if only and not any(page_def[0].startswith(o) for o in only):
                    continue
                if args.real and not page_def[5]:
                    continue
                await asyncio.gather(*[shot(browser, args, page_def, size, scheme, errors, storage, lang)
                                       for size in SIZES for scheme in ("light", "dark")])
                print("done", page_def[0], lang or "", flush=True)
        await browser.close()
    expected = ("401", "500 (Internal", "25-offline")  # guest pages, the error and offline scenarios
    left = sorted({e for e in errors if not any(x in e for x in expected)})
    print("\n".join(left) or "no unexpected console errors")


asyncio.run(main())
