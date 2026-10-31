# Khedma web interface

Angular 22 single-page application with Angular Material, served in production by
nginx (`Dockerfile`, `nginx.conf`). The backend is the FastAPI service in
`../backend`; every API call goes through `/api`.

## Structure

```
src/app/
  core/      API client and models, authentication, theme, PWA, i18n helpers,
             shared empty, loading and error states
  pages/     candidate pages: home, sign-in/sign-up (account), upload, profile,
             matches (swipe deck, match card, explanation, filters), saved
  lab/       administrator laboratory: overview, compare, reactions, catalogue
src/i18n/    en.json and fr.json (Transloco); tests check both have the same keys
tools/       screenshots (screens/), icons (icons/), serving a build (serve.py)
```

## Development server

```bash
npm ci
npx ng serve          # http://localhost:4200
```

`proxy.conf.json` forwards `/api` to the API on `http://127.0.0.1:8000`, so start
the backend first (`uvicorn app.main:app --reload` in `../backend`).

## Tests and build

```bash
npx ng test --watch=false     # unit tests (Vitest)
npx ng build                  # production build in dist/frontend/browser
```

## Installable app (PWA)

Production builds include a service worker (`@angular/service-worker`,
configured in `ngsw-config.json`) and a web manifest (`public/manifest.webmanifest`),
so Khedma can be installed on a phone or a computer and opens like an app.
The service worker keeps the app itself (pages, scripts, styles, fonts and
icons) for offline starts; the API is never cached. Offline, the app shows an
offline screen and comes back by itself when the network does.

`ng serve` never runs the service worker. To try the installed app, build for
production and serve the build with the API behind `/api`:

```bash
npx ng build
python tools/serve.py          # http://localhost:4300, API at http://127.0.0.1:8000
python tools/serve.py --host 0.0.0.0   # also on http://<laptop IP>:4300 for a phone on the same Wi-Fi
```

In Chrome or Edge, the install button appears in the address bar, and
"Install the app" in the account menu. Service workers need `https://` or
`localhost`: to try it on a phone, connect it by USB and forward port 4300 in
`chrome://inspect` (Port forwarding), then open `http://localhost:4300` on the phone.

The icons in `public/icons/` and `public/favicon.ico` are drawn by
`python tools/icons/make_icons.py` (Playwright and Pillow).

## Screenshots

`tools/screens/` takes the screenshots used in the report, at phone and desktop
widths, in both themes and both languages, against a mock API or the running
application; see `tools/screens/README.md`.
