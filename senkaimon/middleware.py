from django.http import HttpResponseNotFound


PUBLIC_WELL_KNOWN_PATHS = frozenset({
    "/.well-known/security.txt",
    "/.well-known/agent.json",
})

BLOCKED_PATH_PREFIXES = (
    "/.git",
    "/.env",
    "/.npmrc",
    "/.yarnrc",
    "/.htaccess",
    "/.htpasswd",
    "/package.json",
    "/package-lock.json",
    "/pnpm-lock.yaml",
    "/yarn.lock",
    "/docker-compose.yml",
    "/requirements.txt",
    "/db.sqlite3",
    "/manage.py",
    "/vite.config.ts",
    "/tsconfig.json",
)

SENSITIVE_NO_STORE_PREFIXES = (
    "/admin/",
    "/administracion/",
    "/cuenta/",
    "/perfil/",
    "/api/cuenta/",
    "/api/perfil/",
    "/api/pedido/",
    "/api/recargas/pedido/",
)

STOREFRONT_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: blob: https:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)

DJANGO_ADMIN_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: https:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


class SecurityPerimeterMiddleware:
    """Block sensitive probe paths and apply OWASP 2025 perimeter headers."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info or request.path or "/"
        normalized = path.lower()

        if (
            (normalized.startswith("/.") and normalized not in PUBLIC_WELL_KNOWN_PATHS)
            or any(
                normalized == prefix or normalized.startswith(f"{prefix}/")
                for prefix in BLOCKED_PATH_PREFIXES
            )
        ):
            response = HttpResponseNotFound()
            response["X-Content-Type-Options"] = "nosniff"
            response["Cache-Control"] = "no-store"
            return response

        response = self.get_response(request)
        response.setdefault("X-Content-Type-Options", "nosniff")
        response.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
        )
        response.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if "Content-Security-Policy" not in response:
            response["Content-Security-Policy"] = (
                DJANGO_ADMIN_CSP
                if normalized.startswith("/administracion/")
                else STOREFRONT_CSP
            )
        if any(normalized.startswith(prefix) for prefix in SENSITIVE_NO_STORE_PREFIXES):
            response["Cache-Control"] = "no-store, private"
            response.setdefault("X-Robots-Tag", "noindex, nofollow")
        return response
