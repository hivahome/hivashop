# accounts/management/commands/test_asanak.py
from django.core.management.base import BaseCommand
from accounts.models import User
from django.conf import settings


class Command(BaseCommand):
    help = 'Test Asanak OTP sending'

    def handle(self, *args, **options):
        if not all([settings.ASANAK_USERNAME, settings.ASANAK_PASSWORD, settings.ASANAK_SOURCE_NUMBER]):
            self.stdout.write(self.style.ERROR('لطفاً تنظیمات آسانک را در settings.py پر کنید'))
            return

        # ایجاد کاربر تست
        test_phone = "09123456789"  # شماره تست خود را وارد کنید

        try:
            # حذف کاربران تست قبلی
            User.objects.filter(phone=test_phone, is_active=False).delete()

            # ایجاد کاربر موقت
            user = User.objects.create_user(
                phone=test_phone,
                password='testpass123',
                is_active=False
            )

            self.stdout.write(f"ارسال OTP به {test_phone}...")
            user.send_otp()
            self.stdout.write(self.style.SUCCESS('✅ OTP با موفقیت ارسال شد'))

            # نمایش کد برای تست
            self.stdout.write(f"کد OTP برای تست: {user.otp_code}")

        except Exception as e:
            self.stdout.write(self.style.ERROR(f'❌ خطا: {str(e)}'))


# accounts/management/commands/test_asanak_integration.py
from django.core.management.base import BaseCommand
from accounts.models import CustomUser
from django.conf import settings


class Command(BaseCommand):
    help = 'Test Asanak OTP integration'

    def handle(self, *args, **options):
        # بررسی تنظیمات
        if not all([settings.ASANAK_USERNAME, settings.ASANAK_PASSWORD, settings.ASANAK_SOURCE_NUMBER]):
            self.stdout.write(self.style.ERROR('❌ تنظیمات آسانک کامل نیست'))
            return

        test_phone = "09123456789"  # شماره تست

        try:
            # پاک‌سازی کاربران تست قبلی
            CustomUser.objects.filter(phone=test_phone, is_active=False).delete()

            # ایجاد کاربر تست
            user = CustomUser.objects.create_user(
                phone=test_phone,
                password='testpass123',
                is_active=False
            )

            self.stdout.write(f"📤 ارسال OTP به {test_phone}...")
            user.send_otp()
            self.stdout.write(self.style.SUCCESS('✅ OTP با موفقیت ارسال شد'))

            # تست تأیید
            self.stdout.write(f"🔢 کد OTP برای تست: {user.otp_code}")
            success, message = user.verify_otp(user.otp_code)

            if success:
                self.stdout.write(self.style.SUCCESS('✅ تأیید OTP موفق'))
            else:
                self.stdout.write(self.style.ERROR(f'❌ تأیید OTP ناموفق: {message}'))

        except Exception as e:
            self.stdout.write(self.style.ERROR(f'❌ خطا: {str(e)}'))