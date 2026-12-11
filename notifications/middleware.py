"""
Adds the notification bell to every signed-in HTML page without editing each
template: one <script> tag is inserted just before </body>. The script builds
the bell, the dropdown, toasts and registers push.
"""
from django.templatetags.static import static

from .services import unread_count

SKIP_PREFIXES = ("/vamsee/", "/static/", "/media/", "/offline/", "/loading/",
                 "/notifications/cron/", "/notifications/api/")
MARKER = b"notifications.js"


class NotificationScriptMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        try:
            return self._inject(request, response)
        except Exception:                       # never break a page because of the bell
            return response

    def _inject(self, request, response):
        if response.status_code != 200 or getattr(response, "streaming", False):
            return response
        if not getattr(request, "user", None) or not request.user.is_authenticated:
            return response
        if request.path.startswith(SKIP_PREFIXES):
            return response
        if "text/html" not in response.get("Content-Type", ""):
            return response
        if response.get("Content-Encoding"):
            return response
        body = response.content
        if MARKER in body:
            return response
        idx = body.rfind(b"</body>")
        if idx == -1:
            return response
        tag = (f'<script src="{static("notifications.js")}?v=1" defer '
               f'data-unread="{unread_count(request.user)}"></script>\n').encode()
        response.content = body[:idx] + tag + body[idx:]
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
        return response
