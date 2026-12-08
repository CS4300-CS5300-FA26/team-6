# Content Security Policy

Every response from Canvas+ carries a `Content-Security-Policy` header, set by
Django's built-in `ContentSecurityPolicyMiddleware` from `SECURE_CSP` in
`canvas_plus/settings.py`. It is defence in depth for pentest item I2 (issue #178):
the syllabus HTML is already sanitised with nh3, and the policy makes sure that if
anything slipped through, the browser still refuses to run it.

## The policy

```
default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'
```

| Directive | Why |
| --- | --- |
| `default-src 'self'` | Scripts, styles, images, frames, fonts, and htmx requests may only come from Canvas+ itself. No `'unsafe-inline'` and no `'unsafe-eval'`, so inline `<script>`, `onload=`/`onerror=` handlers, `<style>` blocks, `style=` attributes, and `eval` are all blocked. |
| `object-src 'none'` | No `<object>` or `<embed>` plugins. PDFs are shown in an `<iframe>`, which `default-src` covers. |
| `base-uri 'none'` | Injected `<base>` tags can't redirect our relative script URLs. |
| `form-action 'self'` | Forms can only post back to Canvas+. |

`frame-ancestors` is left out on purpose: `X-Frame-Options` (DENY, with
`SAMEORIGIN` on the course file viewer) already controls framing, and a CSP
`frame-ancestors` would override it in browsers.

Django's debug error pages opt out of the policy themselves, so local
`DJANGO_DEBUG=True` tracebacks still render.

## Rules for templates

- Put JavaScript in `canvas_plus/static/js/` and load it with
  `<script src="{% static '...' %}">`. Attach event handlers with
  `addEventListener`, never `on...=` attributes.
- Put CSS in `canvas_plus/static/css/`. No `<style>` blocks or `style=` attributes.
  Setting `element.style` from a static script is fine.
- `canvas_plus/test_content_security_policy.py` scans every project template and
  fails if any inline scripts, handlers, styles, or htmx eval attributes sneak back in.
- The Grade Simulator turns off htmx's injected indicator styles and `eval`/`Function`
  support with `<meta name="htmx-config">` in `<head>`. Avoid `hx-indicator`,
  `hx-on`, `hx-vars`, `js:` values, and `hx-trigger` `[...]` event filters (use
  `target:<selector>` or a static script instead); those would need `'unsafe-eval'`.

## Report-only rollout

Set `DJANGO_CSP_REPORT_ONLY=True` to send the same policy as
`Content-Security-Policy-Report-Only` instead. The browser then logs violations in
the developer console without blocking anything. No report endpoint is configured.
Leave it unset (the default) to enforce the policy.
