# Frontend

This project was generated using [Angular CLI](https://github.com/angular/angular-cli) version 22.2.1.

## Development server

To start a local development server, run:

```bash
ng serve
```

Once the server is running, open your browser and navigate to `http://localhost:4200/`. The application will automatically reload whenever you modify any of the source files.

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

## Code scaffolding

Angular CLI includes powerful code scaffolding tools. To generate a new component, run:

```bash
ng generate component component-name
```

For a complete list of available schematics (such as `components`, `directives`, or `pipes`), run:

```bash
ng generate --help
```

## Building

To build the project run:

```bash
ng build
```

This will compile your project and store the build artifacts in the `dist/` directory. By default, the production build optimizes your application for performance and speed.

## Running unit tests

To execute unit tests with the [Vitest](https://vitest.dev/) test runner, use the following command:

```bash
ng test
```

## Running end-to-end tests

For end-to-end (e2e) testing, run:

```bash
ng e2e
```

Angular CLI does not come with an end-to-end testing framework by default. You can choose one that suits your needs.

## Additional Resources

For more information on using the Angular CLI, including detailed command references, visit the [Angular CLI Overview and Command Reference](https://angular.dev/tools/cli) page.
