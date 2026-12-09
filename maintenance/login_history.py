from ipaddress import ip_address

from django.conf import settings
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver
from django.utils import timezone

from .models import LoginRecord


def connection_details(request):
    try:
        peer = ip_address(request.META.get('REMOTE_ADDR', ''))
    except ValueError:
        peer = None
    # Our local Nginx replaces X-Forwarded-For with a single client address.
    if peer and peer.is_loopback and settings.SECURE_PROXY_SSL_HEADER:
        try:
            peer = ip_address(request.META.get('HTTP_X_FORWARDED_FOR', '').strip())
        except ValueError:
            pass
    return {'ip_address': str(peer) if peer else None,
            'user_agent': request.META.get('HTTP_USER_AGENT', '')[:300]}


@receiver(user_logged_in)
def login_succeeded(sender, request, user, **kwargs):
    record = LoginRecord.objects.create(user=user, username=user.get_username(), successful=True,
                                        **connection_details(request))
    request.session['login_record_id'] = record.pk


@receiver(user_login_failed)
def login_failed(sender, credentials, request, **kwargs):
    if request is not None:
        LoginRecord.objects.create(username=str(credentials.get('username', ''))[:150], successful=False,
                                   **connection_details(request))


@receiver(user_logged_out)
def logout_completed(sender, request, user, **kwargs):
    if user is not None and request.session.get('login_record_id'):
        LoginRecord.objects.filter(pk=request.session['login_record_id'], user=user, logged_out_at__isnull=True).update(
            logged_out_at=timezone.now(),
        )
