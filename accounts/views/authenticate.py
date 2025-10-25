import logging
from datetime import timedelta
from django.db import transaction, IntegrityError
from django.contrib.auth.hashers import make_password
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LogoutView
from django.shortcuts import render, redirect
from django.contrib.auth import login, authenticate, get_user_model, logout
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.urls import reverse_lazy
from django.core import signing
from django.core.signing import BadSignature
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.generic import View
from django.utils.translation import gettext_lazy as _


from config.settings import OTP_MAX_ATTEMPTS
from ..forms import SignUpForm, ResendOTPForm


logger = logging.getLogger(__name__)

User = get_user_model()

# ---------------- ویو ثبت‌نام اصلاح شده -----------------
# accounts/views.py
from django.db import transaction


class SignUpView(View):
    template_name = 'accounts/signup.html'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            messages.info(request, _("شما قبلاً وارد شده‌اید."))
            return redirect('pages:home')
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        return render(request, self.template_name, {'form': SignUpForm()})

    def post(self, request):
        form = SignUpForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {'form': form})

        phone = form.cleaned_data['phone']
        password = form.cleaned_data['password']
        email = form.cleaned_data.get('email', '')

        # بررسی وجود کاربر فعال
        with transaction.atomic():
            User.objects.filter(phone=phone, is_active=False).delete()
            try:
                temp_user = User.objects.create_user(
                    phone=phone, password=password, email=email,
                    is_active=False, is_phone_verified=False
                )
            except IntegrityError:
                form.add_error('phone', _('این شماره تلفن قبلاً ثبت شده است.'))
                return render(request, self.template_name, {'form': form})

        # پاک‌سازی کاربران موقت قبلی
        User.objects.filter(phone=phone, is_active=False).delete()

        # پاک‌سازی کاربران موقت قدیمی (بیش از 2 ساعت)
        expiry_time = timezone.now() - timedelta(hours=2)
        User.objects.filter(
            phone=phone,
            is_active=False,
            date_joined__lt=expiry_time
        ).delete()
        # ایجاد کاربر موقت
        try:
            temp_user = User.objects.create_user(
                phone=phone,
                password=password,
                email=email,
                is_active=False,
                is_phone_verified=False
            )
        except Exception as e:
            logger.error(f"Failed to create temp user: {e}")
            form.add_error(None, _('خطا در ایجاد حساب کاربری.'))
            return render(request, self.template_name, {'form': form})

        # ارسال OTP
        try:
            temp_user.send_otp()
            logger.info(f"OTP sent successfully to {phone}")
        except Exception as e:
            logger.error(f"OTP send failed: {e}")
            temp_user.delete()
            form.add_error(None, _(f'ارسال کد تأیید با خطا مواجه شد: {str(e)}'))
            return render(request, self.template_name, {'form': form})

        # ذخیره در session
        request.session['pending_user_id'] = temp_user.id
        request.session.set_expiry(300)

        messages.success(request, _('کد تأیید ارسال شد. لطفاً آن را وارد کنید.'))
        return redirect('accounts:verify_otp')

class VerifyOTPView(View):
    template_name = 'accounts/verify_otp.html'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            messages.info(request, _("شما قبلاً وارد شده‌اید."))
            return redirect('pages:home')
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        if not request.session.get('pending_user_id'):
            messages.error(request, _("مدت اعتبار ثبت‌نام شما منقضی شده است. لطفا دوباره ثبت نام کنید."))
            return redirect("accounts:signup")
        return render(request, self.template_name)

    def post(self, request):
        input_code = (request.POST.get("otp_code") or "").strip()
        user_id = request.session.get('pending_user_id')

        if not user_id:
            messages.error(request, _("مدت اعتبار ثبت‌نام شما منقضی شده است. لطفا دوباره ثبت نام کنید."))
            return redirect("accounts:signup")

        if not input_code or len(input_code) != 5:
            messages.error(request, _("لطفاً کد تأیید 5 رقمی را وارد کنید."))
            return redirect("accounts:verify_otp")

        try:
            with transaction.atomic():  # ✅ تضمین یکپارچگی داده
                user = User.objects.select_for_update().get(
                    id=user_id,
                    is_active=False
                )

                # استفاده از متد verify_otp مدل
                ok, msg = user.verify_otp(input_code)

                if not ok:
                    messages.error(request, msg)

                    if user.is_locked:
                        user.delete()  # حذف کاربر قفل شده
                        request.session.pop('pending_user_id', None)
                        messages.error(request,
                                       _("حساب شما به دلیل تلاش‌های ناموفق قفل شد. لطفاً دوباره ثبت‌نام کنید."))
                        return redirect("accounts:signup")

                    return redirect("accounts:verify_otp")

                # ✅ فعال کردن کاربر - بدون دوباره‌کاری
                user.is_active = True
                user.save(update_fields=['is_active'])

        except User.DoesNotExist:
            messages.error(request, _("کاربر یافت نشد. لطفاً دوباره ثبت‌نام کنید."))
            request.session.pop('pending_user_id', None)
            return redirect("accounts:signup")
        except Exception as e:
            logger.error(f"Unexpected error during OTP verification: {e}")
            messages.error(request, _("خطای سیستمی رخ داد. لطفاً دوباره تلاش کنید."))
            return redirect("accounts:verify_otp")

        # پاک‌سازی session و لاگین
        request.session.pop('pending_user_id', None)
        login(request, user)

        messages.success(request, _("ثبت‌نام با موفقیت انجام شد. خوش آمدید!"))
        return redirect("pages:home")

# def register(request):
#     phone = request.session.get("phone")
#     if not phone:
#         return redirect("request_phone")
#
#     if request.method == "POST":
#         name = request.POST["name"]
#         family = request.POST["family"]
#         password = request.POST["password"]
#
#         user = User.objects.get(phone=phone)
#         user.name = name
#         user.family = family
#         user.set_password(password)
#         user.save()
#
#         login(request, user)
#         return redirect("dashboard")
#     return render(request, "accounts/register.html")
#
# @login_required
# def dashboard(request):
#     return render(request, "accounts/dashboard.html")
#
#
# @login_required
# def edit_profile(request):
#     if request.method == "POST":
#         request.user.name = request.POST["name"]
#         request.user.family = request.POST["family"]
#         request.user.save()
#         messages.success(request, "اطلاعات شما با موفقیت ویرایش شد")
#         return redirect("dashboard")
#     return render(request, "accounts/edit_profile.html")
#
#
# @login_required
# def change_password(request):
#     if request.method == "POST":
#         current_password = request.POST['current_password']
#         new_password = request.POST['new_password']
#
#         if request.user.check_password(current_password):
#             request.user.set_password(new_password)
#             request.user.save()
#             messages.success(request, "رمز عبور شما با موفقیت ویرایش شد")
#             return redirect("dashboard")
#         messages.error(request, "رمز عبور شما اشتباه است")
#     return render(request, "accounts/change_password.html")


# def forgot_password(request):
#     if request.method == "POST":
#         phone = request.POST["phone"]
#         code = generate_code()
#
#         if not valid_phone(phone):
#             messages.error(request, "شماره تماس وارد شده معتبر نمی باشد")
#             return redirect("request_phone")
#
#         request.session["phone"] = phone
#         request.session["code"] = code
#
#         send_sms(phone, f"کد تایید برای تغییر رمز عبور : {code}")
#         return redirect("reset_password")
#     return render(request, "accounts/forgot_password.html")
#
#
# def reset_password(request):
#     if request.method == "POST":
#         input_code = request.POST["code"]
#         phone = request.session.get("phone")
#         courrect_code = request.session.get("code")
#         new_password = request.POST["new_password"]
#
#         if input_code == courrect_code:
#             user = User.objects.get(phone=phone)
#             user.set_password(new_password)
#             user.save()
#             messages.success(request, "رمز عبور با موفقیت بازگردانی شد")
#             return redirect("login")
#
#         messages.error(request, "کد تایید اشتباه است")
#     return render(request, "accounts/reset_password.html")





