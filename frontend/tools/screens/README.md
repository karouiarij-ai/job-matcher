# Screenshots of every page

Phone (390 px) and desktop (1440 px), light and dark, for the UI review and
for chapter 6 of the report.

## With example data (no database)

```bash
cd frontend
npx ng build --configuration development
python tools/screens/mock_api.py                 # serves the build on :4300
python tools/screens/shoot.py --out shots/run1   # in a second terminal
python tools/screens/sheet.py shots/run1 shots/run1-sheets
```

`mock_api.py` answers every API route with example data and picks a
scenario from the `X-Mock` header (empty deck, API error, loading, CV being
read...), so the empty, error and loading states can be captured too.

## With your real data

Start FastAPI and `ng serve`, then:

```powershell
$env:KHEDMA_EMAIL = "you@example.com"; $env:KHEDMA_PASSWORD = "..."
python tools/screens/shoot.py --real --base http://localhost:4200 --out shots/real --scale 2
```

The states that need a special server answer are skipped in this mode.
Add `--compare-cv <id>` to choose the CV shown on the Compare page (the id is
the `cv=` value in the page's address); by default it opens on the first test CV.

## In French and English

Add `--lang fr,en` to either mode: every page is shot in each language, and
the file names end in `-fr` or `-en` (`sheet.py` makes one sheet per
language). Guest pages follow the browser's language; once signed in, the
account's language decides, so in `--real` mode the script sets it with
`PATCH /auth/me` before each language and leaves the account on the last
one (switch it back from the account menu).

Needs `pip install playwright` and `python -m playwright install chromium`
(about 150 MB), or `PW_CHROMIUM` pointing at a Chromium already installed.
`shots/` is ignored by Git.
