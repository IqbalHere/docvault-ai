from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from .models import User

DEMO_PERSONAS = {
    'finance-admin': 'finance_admin',
    'finance_admin': 'finance_admin',
    'engineering-intern': 'eng_intern',
    'engineering_intern': 'eng_intern',
    'demo-guest': 'demo_guest',
    'demo_guest': 'demo_guest',
}


def landing_page(request):
    """Public landing page with architecture highlights and 1-Click Demo RBAC buttons."""
    return render(
        request,
        'accounts/landing.html',
        {
            'demo_rate_limit': getattr(settings, 'DEMO_RATE_LIMIT_PER_HOUR', 20),
        },
    )


@require_POST
def demo_login(request, persona: str):
    """Authenticate immediately as a pre-seeded demo persona without registration."""
    username = DEMO_PERSONAS.get(persona.lower().strip())
    if not username:
        return HttpResponseBadRequest('Unknown demo persona.')

    user = User.objects.filter(username=username, is_active=True).select_related('organization').first()
    if user is None:
        messages.error(
            request,
            'Demo fixtures have not been seeded yet. Run `python manage.py seed_demo_data`.',
        )
        return redirect('landing_page')

    login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    next_url = request.POST.get('next') or request.GET.get('next') or '/chat/'
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = '/chat/'
    return redirect(next_url)


def login_view(request):
    """Standard credential login for seeded or created organization accounts."""
    if request.user.is_authenticated:
        return redirect('chat_workspace')

    error = None
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            next_url = request.POST.get('next') or request.GET.get('next') or '/chat/'
            if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                next_url = '/chat/'
            return redirect(next_url)
        error = 'Invalid username or password.'

    return render(request, 'accounts/login.html', {'error': error})


@require_POST
def logout_view(request):
    """Log out user and instruct browser to clear site session data."""
    logout(request)
    response = redirect('landing_page')
    response['Clear-Site-Data'] = '"cookies", "storage"'
    return response
