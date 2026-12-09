from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .access import technicians_for_password_reset
from .forms import AccountDetailsForm, ProfileForm, SessionLoginForm
from .media import discard_replaced_file, media_response, media_transaction
from .models import UserProfile


class SessionLoginView(LoginView):
    template_name = 'registration/login.html'
    authentication_form = SessionLoginForm

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.session.set_expiry(settings.SESSION_COOKIE_AGE if form.cleaned_data['remember_me'] else 0)
        return response


class ProfilePasswordChangeView(SuccessMessageMixin, PasswordChangeView):
    template_name = 'maintenance/form.html'
    success_url = reverse_lazy('profile')
    success_message = 'Password Anda berhasil diubah.'
    extra_context = {'title': 'Ubah password', 'active_nav': 'profile', 'cancel_url': success_url,
                     'cancel_label': 'Kembali ke profil'}


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
@media_transaction()
def profile(request):
    user = request.user
    data = None
    if request.method == 'POST':
        user = get_user_model().objects.select_for_update().get(pk=user.pk)
        data = request.POST
    details = getattr(user, 'profile', None) or UserProfile(user=user)
    previous_photo = details.photo
    account_form = AccountDetailsForm(data, instance=user)
    profile_form = ProfileForm(data, request.FILES or None, instance=details)
    if data is not None:
        account_valid = account_form.is_valid()
        profile_valid = profile_form.is_valid()
        if account_valid and profile_valid:
            account_form.save(commit=False).save(update_fields=account_form.Meta.fields)
            profile_form.save()
            discard_replaced_file(previous_photo, details.photo)
            messages.success(request, 'Profil Anda tersimpan.')
            return redirect('profile')
    return render(request, 'maintenance/profile.html', {
        'title': 'Profil saya', 'active_nav': 'profile', 'account_form': account_form, 'profile_form': profile_form,
        'has_photo': bool(previous_photo),
    })


@login_required
def profile_photo(request):
    details = get_object_or_404(UserProfile, user=request.user)
    return media_response(request, details.photo)


@login_required
@sensitive_post_parameters('new_password1', 'new_password2')
@never_cache
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def technician_password(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied('Hanya administrator yang dapat mengganti password teknisi.')
    accounts = technicians_for_password_reset()
    if request.method == 'POST':
        accounts = accounts.select_for_update()
    technician = get_object_or_404(accounts, pk=pk)
    form = SetPasswordForm(technician, request.POST if request.method == 'POST' else None)
    if form.is_valid():
        form.save(commit=False).save(update_fields=['password'])
        messages.success(request, f'Password teknisi {technician.get_username()} berhasil diubah.')
        return redirect('team_list')
    return render(request, 'maintenance/form.html', {
        'title': f'Ganti password teknisi · {technician.get_username()}', 'active_nav': 'team', 'form': form,
        'cancel_url': reverse('team_list'), 'cancel_label': 'Kembali ke akun tim',
    })
