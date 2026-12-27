import base64
import secrets


class SecurityHeadersMiddleware:
    """Apply baseline HTTP security headers and per-request CSP nonces."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        nonce = base64.b64encode(secrets.token_bytes(16)).decode('ascii')
        request.csp_nonce = nonce
        response = self.get_response(request)

        response.setdefault('X-Content-Type-Options', 'nosniff')
        response.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        response.setdefault('Permissions-Policy', 'camera=(), geolocation=(), microphone=()')
        response.setdefault('Cross-Origin-Opener-Policy', 'same-origin-allow-popups')
        response.setdefault('Cross-Origin-Resource-Policy', 'same-origin')

        if 'Content-Security-Policy' not in response:
            csp = (
                f"default-src 'self'; "
                f"script-src 'self' 'nonce-{nonce}'; "
                f"style-src 'self' 'unsafe-inline'; "
                f"img-src 'self' data:; "
                f"font-src 'self'; "
                f"connect-src 'self'; "
                f"object-src 'none'; "
                f"base-uri 'none'; "
                f"frame-ancestors 'none'"
            )
            response['Content-Security-Policy'] = csp

        return response
