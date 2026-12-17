from .access import is_manager, visible_tickets


def navigation(request):
    if not request.user.is_authenticated:
        return {}
    manager = is_manager(request.user)
    raw_name = (request.user.first_name or request.user.get_full_name() or request.user.username).strip()
    first_name = raw_name.split()[0] if raw_name else request.user.username
    return {
        'is_manager': manager,
        'review_count': visible_tickets(request.user).filter(status='Review').count(),
        'role_name': 'Administrator' if request.user.is_superuser else ('Manager' if manager else 'Teknisi'),
        'first_name': first_name,
    }
