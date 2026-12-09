import io
import random
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .media import WEBP_MAX_BYTES
from .models import Asset, AssetPhoto, LoginRecord, UserProfile, current_year


def png_bytes(noisy=False):
    image = Image.new('RGBA', (12, 24), (0, 120, 80, 128))
    if noisy:
        width, height = 1400, 1100
        image = Image.frombytes('RGB', (width, height), random.Random(7).randbytes(width * height * 3))
    output = io.BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()


class AccountTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = 'Testing-device-019!'
        users = get_user_model().objects
        cls.tech = users.create_user('teknisi-profil', password=cls.password)
        cls.tech.groups.add(Group.objects.get(name='Teknisi'))
        cls.manager = users.create_user('manager-profil', password=cls.password)
        cls.manager.groups.add(Group.objects.get(name='Manager'))
        cls.admin = users.create_superuser('admin-profil', password=cls.password)

    def setUp(self):
        self.media = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=self.media))

    def test_database_login_sessions_and_history(self):
        url = reverse('login')
        credentials = {'username': self.tech.username, 'password': self.password}
        self.client.post(url, {**credentials, 'password': 'incorrect'}, REMOTE_ADDR='192.0.2.4')
        failed = LoginRecord.objects.get()
        self.assertFalse(failed.successful)
        self.assertEqual(failed.username, self.tech.username)
        self.assertEqual(failed.ip_address, '192.0.2.4')
        self.assertFalse(Session.objects.exists())
        first = self.client.post(url, credentials, HTTP_USER_AGENT='Browser A', REMOTE_ADDR='192.0.2.1',
                                 HTTP_X_FORWARDED_FOR='192.0.2.99')
        self.assertEqual(first.status_code, 302)
        self.assertFalse(first.cookies[settings.SESSION_COOKIE_NAME]['expires'])
        session = Session.objects.get(pk=self.client.session.session_key)
        record = LoginRecord.objects.get(pk=session.get_decoded()['login_record_id'])
        self.assertEqual((record.user_id, record.ip_address, record.user_agent), (self.tech.pk, '192.0.2.1', 'Browser A'))
        second = Client()
        with override_settings(SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO', 'https')):
            remembered = second.post(url, {**credentials, 'remember_me': 'on'}, REMOTE_ADDR='127.0.0.1',
                                     HTTP_X_FORWARDED_FOR='2001:db8::2')
        self.assertEqual(int(remembered.cookies[settings.SESSION_COOKIE_NAME]['max-age']), settings.SESSION_COOKIE_AGE)
        self.assertTrue(LoginRecord.objects.filter(ip_address='2001:db8::2', successful=True).exists())
        profile_page = self.client.get(reverse('profile'))
        self.assertEqual(profile_page.status_code, 200)
        self.assertNotContains(profile_page, 'Riwayat login')
        self.client.post(reverse('logout'))
        record.refresh_from_db()
        self.assertIsNotNone(record.logged_out_at)
        self.assertFalse(Session.objects.filter(pk=session.pk).exists())
        self.assertEqual(second.get(reverse('profile')).status_code, 200)
        self.assertIsNone(LoginRecord.objects.get(pk=second.session['login_record_id']).logged_out_at)

    def test_profile_validation_ownership_and_password_change(self):
        self.client.force_login(self.tech)
        url = reverse('profile')
        self.assertContains(self.client.get(url), 'NIK / NIP / NIM')
        self.assertFalse(UserProfile.objects.exists())
        fields = {'first_name': 'Sari', 'last_name': 'Utami', 'email': 'sari@example.test',
                  'identity_number': '00123', 'whatsapp': '+62 812-0000', 'study_program': 'Teknik Mesin',
                  'department': 'Rekayasa', 'division': 'Bengkel', 'birth_year': '1996', 'user': self.manager.pk}
        for invalid in [{'birth_year': current_year() + 1}, {'birth_year': '1996-07-04'}, {'email': 'salah'}, {'whatsapp': 'huruf'}]:
            self.assertEqual(self.client.post(url, {**fields, **invalid}).status_code, 200)
            self.assertFalse(UserProfile.objects.exists())
        self.tech.refresh_from_db()
        self.assertEqual(self.tech.first_name, '')
        self.assertRedirects(self.client.post(url, fields), url)
        self.tech.refresh_from_db()
        details = UserProfile.objects.get()
        self.assertEqual((self.tech.get_full_name(), self.tech.email, details.user_id), ('Sari Utami', fields['email'], self.tech.pk))
        for key in ['identity_number', 'whatsapp', 'study_program', 'department', 'division']:
            self.assertEqual(getattr(details, key), fields[key])
        self.assertEqual(details.birth_year, 1996)
        before = self.client.session['login_record_id']
        change = reverse('password_change')
        new_password = 'Improved-device-527!'
        data = {'old_password': 'incorrect', 'new_password1': new_password, 'new_password2': new_password}
        self.assertEqual(self.client.post(change, data).status_code, 200)
        self.assertRedirects(self.client.post(change, {**data, 'old_password': self.password}), url)
        self.tech.refresh_from_db()
        self.assertTrue(self.tech.check_password(new_password))
        self.assertEqual(self.client.session['login_record_id'], before)
        self.client.post(reverse('logout'))
        self.assertIsNotNone(LoginRecord.objects.get(pk=before).logged_out_at)

    def test_only_administrator_can_reset_technician_password(self):
        self.tech.is_staff = True
        self.tech.save(update_fields=['is_staff'])
        target = reverse('technician_password', args=[self.tech.pk])
        new_password = 'Different-machine-173!'
        data = {'new_password1': new_password, 'new_password2': new_password}
        technician_session = Client()
        technician_session.force_login(self.tech)
        for user in [self.tech, self.manager]:
            self.client.force_login(user)
            self.assertEqual(self.client.post(target, data).status_code, 403)
        self.assertNotContains(self.client.get(reverse('team_list')), target)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('team_list')), target)
        self.manager.groups.add(Group.objects.get(name='Teknisi'))
        for protected in [self.manager, self.admin]:
            self.assertEqual(self.client.post(reverse('technician_password', args=[protected.pk]), data).status_code, 404)
        self.assertEqual(self.client.post(target, {**data, 'new_password2': 'mismatch'}).status_code, 200)
        self.assertRedirects(self.client.post(target, data), reverse('team_list'))
        self.tech.refresh_from_db()
        self.assertFalse(self.tech.check_password(self.password))
        self.assertTrue(self.tech.check_password(new_password))
        self.assertEqual(technician_session.get(reverse('profile')).status_code, 302)
        self.assertEqual(self.client.get(reverse('team_list')).status_code, 200)

    def test_profile_large_photo_preserves_original_and_replaces_both_files(self):
        raw = png_bytes(noisy=True)
        self.assertGreater(len(raw), 2 * 1024 * 1024)
        self.client.force_login(self.tech)
        profile, url = reverse('profile'), reverse('profile_photo')
        self.assertRedirects(self.client.post(profile, {'photo': SimpleUploadedFile('profil.png', raw)}), profile)
        field = UserProfile.objects.get().photo
        storage = field.storage
        self.assertTrue(storage.exists(storage.preview_name(field.name)))
        response = self.client.get(url)
        self.assertEqual(response['Content-Type'], 'image/webp')
        webp = b''.join(response.streaming_content)
        self.assertLessEqual(len(webp), WEBP_MAX_BYTES)
        self.assertEqual(Image.open(io.BytesIO(webp)).format, 'WEBP')
        original = self.client.get(url, {'original': 1})
        self.assertIn('attachment', original['Content-Disposition'])
        self.assertEqual(b''.join(original.streaming_content), raw)
        other = Client()
        self.assertEqual(other.get(url).status_code, 302)
        other.force_login(self.manager)
        self.assertEqual(other.get(url, {'original': 1, 'user': self.tech.pk}).status_code, 404)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(profile, {'photo': SimpleUploadedFile('profil.png', png_bytes())}), profile)
        self.assertFalse(storage.exists(field.name))
        self.assertFalse(storage.exists(storage.preview_name(field.name)))
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(profile, {'photo-clear': 'on'}), profile)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(any(path.is_file() for path in Path(self.media).rglob('*')))

    def test_deleting_account_removes_profile_photo_after_commit(self):
        user = get_user_model().objects.create_user('sementara')
        field = UserProfile.objects.create(user=user, photo=SimpleUploadedFile('foto.png', png_bytes())).photo
        with self.captureOnCommitCallbacks(execute=True):
            user.delete()
            self.assertTrue(field.storage.exists(field.name))
        self.assertFalse(field.storage.exists(field.name))
        self.assertFalse(field.storage.exists(field.storage.preview_name(field.name)))

    def test_admin_history_and_asset_upload(self):
        history = reverse('admin:maintenance_loginrecord_changelist')
        self.manager.is_staff = True
        self.manager.save(update_fields=['is_staff'])
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(history).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(history), self.manager.username)
        raw = png_bytes()
        response = self.client.post(reverse('admin:maintenance_asset_add'), {
            'nama_mesin': 'Mesin admin', 'kode_asset': 'A1', 'status': 'Operasional', 'kondisi': 'Baik',
            'maintenance_anchor': '2025-01-01', 'gambar': SimpleUploadedFile('admin.png', raw), '_save': 'Simpan',
        })
        self.assertEqual(response.status_code, 302)
        field = Asset.objects.get(kode_asset='A1').gambar
        with field.storage.open(field.name) as original, field.storage.open_preview(field.name) as preview:
            self.assertEqual(original.read(), raw)
            with Image.open(preview) as frame:
                self.assertEqual(frame.format, 'WEBP')
                self.assertEqual(frame.getpixel((0, 0))[3], 128)

    def test_gallery_legacy_preview_and_rollback(self):
        self.client.force_login(self.manager)
        asset = Asset.objects.create(kode_asset='QA', nama_mesin='Mesin')
        raw = png_bytes()
        url = reverse('asset_photo_upload', args=[asset.asset_uid])
        self.assertEqual(self.client.post(url, {'photos': SimpleUploadedFile('mesin.png', raw)}).status_code, 302)
        photo = asset.photos.get()
        url = reverse('asset_photo', args=[asset.asset_uid, photo.pk])
        preview = Path(photo.image.storage.path(photo.image.storage.preview_name(photo.image.name)))
        self.assertTrue(preview.is_file())
        preview.unlink()  # Simulate an upload from before WebP support.
        response = self.client.get(url)
        self.assertEqual(Image.open(io.BytesIO(b''.join(response.streaming_content))).format, 'WEBP')
        self.assertTrue(preview.is_file())
        self.assertEqual(b''.join(self.client.get(url, {'original': 1}).streaming_content), raw)
        files = {path for path in Path(self.media).rglob('*') if path.is_file()}
        with patch.object(AssetPhoto.objects, 'create', side_effect=RuntimeError('Simulated gallery failure')):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse('asset_create'), {'kode_asset': 'ROLLBACK', 'nama_mesin': 'Rollback',
                    'maintenance_anchor': '2025-01-01', 'kondisi': 'Baik', 'status': 'Operasional',
                    'gambar': SimpleUploadedFile('utama.png', raw), 'photos': SimpleUploadedFile('lain.png', raw)})
        self.assertFalse(Asset.objects.filter(kode_asset='ROLLBACK').exists())
        self.assertEqual({path for path in Path(self.media).rglob('*') if path.is_file()}, files)
