# Cosmic Frontend Refresh Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restyle the existing four-page local video workflow to match the supplied dark cosmic reference while preserving every backend route, form payload, refresh rule, and workflow behavior.

**Architecture:** Keep the current Jinja templates and data contracts. Replace the sidebar shell with a responsive top navigation, add a CSS-only cosmic hero to the product page, and apply one dark glass design system to existing cards, forms, tables, task timelines, video preview, and empty states. JavaScript remains limited to the current file-selection and submit-lock behavior.

**Tech Stack:** Jinja2 templates, semantic HTML, CSS, vanilla JavaScript, FastAPI TestClient, pytest.

## Global Constraints

- Modify only `src/video_director/templates/`, `src/video_director/static/`, frontend assertions in `tests/integration/test_web.py`, and this plan.
- Do not modify Python application code, database schema/data, provider calls, prompt compilation, task stages, routes, form action URLs, or form field names.
- Do not copy the reference site's name, logo, whale artwork, or raster assets; reproduce only the dark cosmic visual language.
- Preserve desktop, tablet, and mobile usability, keyboard focus visibility, and reduced-motion behavior.
- Leave all changes uncommitted for review and easy rollback.

---

### Task 1: Frontend structure contract

**Files:**
- Modify: `tests/integration/test_web.py`
- Modify: `src/video_director/templates/base.html`
- Modify: `src/video_director/templates/products.html`

**Interfaces:**
- Consumes: existing `GET /products`, `GET /runs/new`, `GET /runs`, `GET /runs/{id}` responses.
- Produces: `.cosmic-shell`, `.cosmic-nav`, `.cosmic-hero`, and unchanged forms/actions.

- [ ] Add failing TestClient assertions for the cosmic shell, horizontal navigation, landing hero, and absence of the old sidebar.
- [ ] Run `./.venv/bin/pytest tests/integration/test_web.py::test_redesigned_dashboard_pages_and_thumbnail_render -q` and confirm it fails because the new classes are absent.
- [ ] Replace the base sidebar/topbar markup with a horizontal top navigation that links to `/products`, `/runs/new`, and `/runs`.
- [ ] Add a CSS-only product-page hero with the headline `让每个 SKU 自动变成短视频`, existing route links, and decorative non-content artwork.
- [ ] Re-run the targeted test and confirm it passes.

### Task 2: Dark cosmic design system

**Files:**
- Modify: `src/video_director/static/app.css`
- Modify: `src/video_director/static/app.js`

**Interfaces:**
- Consumes: all existing class names in the four Jinja templates.
- Produces: dark cosmic surfaces, gradients, responsive navigation/cards/tables, and an optional mobile nav toggle.

- [ ] Add a failing assertion that the stylesheet exposes the dark color scheme and cosmic background tokens.
- [ ] Run the targeted integration test and confirm the token assertion fails.
- [ ] Add the dark palette, star-field background, glass panels, gradient actions, redesigned product cards, forms, task table, task timeline, result column, responsive breakpoints, focus styles, and reduced-motion rules.
- [ ] If needed for small screens, add a progressive-enhancement navigation toggle without changing any server interaction.
- [ ] Re-run the targeted integration test and confirm it passes.

### Task 3: Full regression and visual verification

**Files:**
- Verify: `src/video_director/templates/*.html`
- Verify: `src/video_director/static/app.css`
- Verify: `src/video_director/static/app.js`

**Interfaces:**
- Consumes: running local app at `http://127.0.0.1:8765`.
- Produces: verified desktop and narrow-screen pages with intact workflow controls.

- [ ] Run `./.venv/bin/pytest -q` and require 29 passing tests, one paid smoke skip, and no new failures.
- [ ] Run `git diff --name-only` and confirm no backend Python, schema, configuration, or data file is modified.
- [ ] Inspect `/products`, `/runs/new`, `/runs`, and one `/runs/{id}` page at desktop width.
- [ ] Inspect the product page and create page at a narrow viewport, confirming navigation, forms, cards, and tables remain usable.
- [ ] Verify the upload form, create-run form, product analysis form, retry form, video source, and download link retain their original methods, action URLs, names, and destinations.
