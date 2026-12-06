"""Resolve login client addresses according to the trusted ingress setting."""
from ipaddress import ip_address

from django.conf import settings


def get_client_ip(request):
    """Use the rightmost valid forwarded address only behind trusted ingress."""
    remote_addr = request.META.get("REMOTE_ADDR")
    if not settings.HEROKU_TRUSTED_INGRESS:
        return remote_addr

    forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR", "")
    for candidate in reversed(forwarded_for.split(",")):
        try:
            return str(ip_address(candidate.strip()))
        except ValueError:
            continue

    return remote_addr
