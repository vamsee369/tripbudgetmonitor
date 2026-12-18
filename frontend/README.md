# Frontend build tooling

The built files are **committed** (`static/css/tailwind.css`, `static/vendor/tabler/*`), so deploying
on Render needs **no Node**. You only need Node when you change Tailwind classes or add a new icon.

```bash
cd frontend && npm install        # once
npm run build:css                 # after adding/changing tw- classes in any template
npm run build:icons               # after using a NEW icon, e.g. <i class="ti ti-rocket">
npm run check:icons               # fails if a used icon is missing from the subset
```

After rebuilding, bump the `?v=` on that file in `templates/base.html` **and** in
`PRECACHE_ASSETS` in `static/service-worker.js` (and raise `CACHE_NAME`). The service worker serves
static files cache-first, so an un-bumped URL keeps showing the old file on phones.

## Writing a page
```django
{% extends "base.html" %}
{% block title %}My page{% endblock %}
{% block extra_head %}<style>/* page CSS */</style>{% endblock %}
{% block content %} ... {% endblock %}
{% block extra_js %}<script>...</script>{% endblock %}
```
Tailwind utilities are prefixed: `tw-flex`, `tw-bg-panel`, `tw-text-ink` (colours follow the page's
light/dark CSS variables). Preflight is off, so Tailwind never restyles existing pages.

## Page CSS / JS (cached files, not inline)
Each page's own CSS and JavaScript live in `static/css/pages/<page>.css` and `static/js/pages/<page>.js`
(shared navigation script: `static/js/shell.js`). Edit those files, not the HTML, then run:

```bash
python3 frontend/bump_assets.py          # refreshes every ?v=<hash> and the offline precache list
python3 frontend/bump_assets.py --check  # verifies versions are current (changes nothing)
```
and raise `CACHE_NAME` in `static/service-worker.js`.

Values that Django has to inject into a script (a trip id, a URL, a CSRF token, JSON data) are passed in a
tiny inline `<script>window.TBM_PAGE = Object.assign(window.TBM_PAGE || {}, {...})</script>` placed just
above the page's script tag; the cached file reads `window.TBM_PAGE.<name>`. Never put `{{ }}` / `{% %}`
inside a `.js` file - static files are not rendered by Django.
