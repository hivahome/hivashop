from django.db import models
from django.db import models
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django_countries.fields import CountryField
from django.conf import settings
from datetime import timedelta
import random
import logging

from accounts.validators import validate_iranian_mobile
from accounts.services.otp_service import send_sms_via_asanak

logger = logging.getLogger(__name__)

# ØªÙ†Ø¸ÛŒÙ…Ø§Øª
OTP_EXPIRE_MINUTES = getattr(settings, 'OTP_EXPIRE_MINUTES', 5)
OTP_MAX_ATTEMPTS = getattr(settings, 'OTP_MAX_ATTEMPTS', 5)
LOGIN_MAX_ATTEMPTS = getattr(settings, 'LOGIN_MAX_ATTEMPTS', 5)


class UserManager(BaseUserManager):
    def create_user(self, phone, password=None, **extra_fields):
        if not phone:
            raise ValueError('Phone number is required')

        if not password:
            raise ValueError('Password is required')

        user = self.model(
            phone=phone,
            is_staff=extra_fields.pop('is_staff', False),
            is_active=extra_fields.pop('is_active', True),
            is_superuser=extra_fields.pop('is_superuser', False),
            **extra_fields
        )
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)

        return self.create_user(phone, password, **extra_fields)


class CustomUser(AbstractBaseUser, PermissionsMixin):
    phone = models.CharField(
        max_length=15,
        unique=True,
        verbose_name=_('Phone Number'),
        validators=[validate_iranian_mobile]
    )

    # Main fields
    email = models.EmailField(_('Email'), blank=True, null=True)
    is_active = models.BooleanField(_('Active'), default=True)
    is_staff = models.BooleanField(_('Staff'), default=False)
    is_superuser = models.BooleanField(_('Superuser'), default=False)

    date_joined = models.DateTimeField(_('Registration Date'), auto_now_add=True)

    # Verification fields
    is_phone_verified = models.BooleanField(_('Phone Verified'), default=False)

    # Security fields
    otp_code = models.CharField(max_length=5, null=True, blank=True)
    otp_created_at = models.DateTimeField(null=True, blank=True)
    otp_attempts = models.PositiveIntegerField(default=0)
    login_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)


#______________change phone_________
    new_phone = models.CharField(
        max_length=15, unique=True, null=True, blank=True, validators=[validate_iranian_mobile],
        verbose_name=_('Ø´Ù…Ø§Ø±Ù‡ Ø¬Ø¯ÛŒØ¯ (Ø¯Ø± Ø§Ù†ØªØ¸Ø§Ø± ØªØ£ÛŒÛŒØ¯)'))

    # OTP for phone number change verification
    phone_change_otp = models.CharField(max_length=5, null=True, blank=True)
    phone_change_otp_created = models.DateTimeField(null=True, blank=True)
    phone_change_otp_attempts = models.PositiveIntegerField(default=0)

    objects = UserManager()

    USERNAME_FIELD = 'phone'
    REQUIRED_FIELDS = []

    class Meta:
        verbose_name = _('User')
        verbose_name_plural = _('Users')
        db_table = 'accounts_customuser'

    def __str__(self):
        return self.phone

    def clean(self):
        """Model validation before saving"""
        super().clean()

        # Phone number validation
        try:
            self.phone = validate_iranian_mobile(self.phone)
        except ValidationError as e:
            raise ValidationError({'phone': e.messages})

    def save(self, *args, **kwargs):
        """Save user with required logic"""
        self.clean()

        # If user is superuser, set phone as verified
        if self.is_superuser:
            self.is_phone_verified = True
            self.bypass_phone_verification = True

        super().save(*args, **kwargs)

    def get_full_name(self):
        if hasattr(self, 'profile'):
            return self.profile.get_full_name()
        return self.phone

    def get_short_name(self):
        if hasattr(self, 'profile') and self.profile.first_name:
            return self.profile.first_name
        return self.phone

    # Ù…ØªØ¯Ù‡Ø§ÛŒ OTP
    def generate_otp(self):
        """Generate and save OTP code with error management """
        try:
            # Generate 5-digit code
            otp_code = f"{random.randint(0, 99999):05d}"

            # Update fields
            self.otp_code = otp_code
            self.otp_created_at = timezone.now()
            self.otp_attempts = 0

            ## Save to database
            if self.pk:  # User exists in database
                self.save(update_fields=['otp_code', 'otp_created_at', 'otp_attempts'])
            else:  # New user
                self.save()   # Initial save

            logger.info(f"OTP generated for user {self.phone}")
            return otp_code

        except Exception as e:
            logger.error(f"Failed to generate OTP for {self.phone}: {str(e)}")
            raise
    def is_otp_expired(self):
        """ Check OTP expiration """
        if not self.otp_created_at:
            return True
        return timezone.now() > self.otp_created_at + timedelta(minutes=OTP_EXPIRE_MINUTES)

    @property
    def is_locked(self):
        """ Check if account is locked """
        if self.locked_until and timezone.now() < self.locked_until:
            return True
        elif self.locked_until and timezone.now() >= self.locked_until:
            self.unlock_account()
            return False
        return False

    def lock_account(self, minutes=30):
        """ Lock account """
        self.locked_until = timezone.now() + timedelta(minutes=minutes)
        self.save()

    def unlock_account(self):
        """ Unlock account """
        self.locked_until = None
        self.otp_attempts = 0
        self.login_attempts = 0
        self.save()

    def send_otp(self):
        """
        Final version with professional error management
        """
        try:
            # Check if account is locked
            if self.is_locked:
                if self.locked_until and timezone.now() < self.locked_until:
                    remaining = (self.locked_until - timezone.now()).seconds // 60
                    raise Exception(f"Account is locked. Please try again in {remaining} minutes.")
                else:
                    self.unlock_account()

            # Generate and save OTP
            otp_code = self.generate_otp()


            # Send via Asanak
            from accounts.services.asanak_service import asanak_service
            success, message = asanak_service.send_otp(self.phone, otp_code)

            if not success:
                logger.error(f"OTP sending failed for {self.phone}: {message}")
                # Remove saved OTP since sending failed
                self.otp_code = None
                self.otp_created_at = None
                self.save(update_fields=['otp_code', 'otp_created_at'])
                raise Exception(message)

            self.otp_code = otp_code
            self.otp_created_at = timezone.now()
            self.otp_attempts = 0
            self.save(update_fields=['otp_code', 'otp_created_at', 'otp_attempts'])

            logger.info(f"OTP sent successfully to {self.phone}")
            return True

        except Exception as e:
            logger.error(f"Failed to send OTP to {self.phone}: {str(e)}")
            raise Exception(f"Error sending verification code: {str(e)}")

def verify_otp(self, code):
    """ Verify OTP - all logic here """
    input_code = str(code).strip()

    if self.is_locked:
        return False, "Account is locked. Please try again in a few minutes."

    if not self.otp_code or not self.otp_created_at:
        return False, "Verification code does not exist or has expired."

    if self.is_otp_expired():
        return False, "Verification code has expired."

    stored_code = str(self.otp_code).strip()
    if input_code == stored_code:
        # ✅ Successful verification - all changes here
        self.otp_code = None
        self.otp_created_at = None
        self.otp_attempts = 0
        self.is_phone_verified = True  # ✅ Verification is done here
        self.save(update_fields=[
            'otp_code', 'otp_created_at', 'otp_attempts', 'is_phone_verified'
        ])
        return True, "Verification successful"
    else:
        # تأیید ناموفق
        self.otp_attempts += 1
        remaining_attempts = OTP_MAX_ATTEMPTS - self.otp_attempts

        if self.otp_attempts >= OTP_MAX_ATTEMPTS:
            self.lock_account()
            self.save()
            return False, "Invalid verification code. Account locked."
        else:
            self.save(update_fields=['otp_attempts'])
            return False, f"Invalid verification code. {remaining_attempts} attempts remaining."


# accounts/models.py
class UserRegistrationTemp(models.Model):
    phone = models.CharField(max_length=15, validators=[validate_iranian_mobile])
    password = models.CharField(max_length=128)  # Hashed password
    email = models.EmailField(blank=True)
    otp_code = models.CharField(max_length=5)
    otp_created_at = models.DateTimeField(auto_now_add=True)
    otp_attempts = models.PositiveIntegerField(default=0)
    is_locked = models.BooleanField(default=False)
    locked_until = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Temp registration: {self.phone}"

User = get_user_model()

class UserProfile(models.Model):
    user = models.OneToOneField( User, on_delete=models.CASCADE, related_name='profile', verbose_name=_('User'))

    # Personal information
    first_name = models.CharField(_('first name'), max_length=100, blank=True)
    last_name = models.CharField(_('last name'), max_length=100, blank=True)
    national_code = models.CharField(_('national code'), max_length=10, blank=True)
    birth_date = models.DateField(_('birthdate'), null=True, blank=True)

    # Contact information
    email = models.EmailField(_('email'), blank=True, null=True)
    phone = models.CharField(_('mobile phone'), max_length=15, blank=True, validators=[validate_iranian_mobile])
    emergency_contact = models.CharField(_('Emergency contact'), max_length=20, blank=True, null=True)

    # Address
    country = CountryField(_('Country'), blank=True, null=True)
    province = models.CharField(_('province'), max_length=100, blank=True)
    city = models.CharField(_('city'), max_length=100, blank=True)
    address = models.TextField(_('address'), blank=True)
    postal_code = models.CharField(_('postal code'), max_length=10, blank=True)

    # Settings
    email_notifications = models.BooleanField(_('email nonifications'), default=True)
    sms_notifications = models.BooleanField(_('sms notifications'), default=True)

    created_at = models.DateTimeField(_('created at'), auto_now_add=True)
    updated_at = models.DateTimeField(_('updated at'), auto_now=True)

    class Meta:
        verbose_name = _('User Profile')
        verbose_name_plural = _('User Profiles')

    def __str__(self):
        return f"{self.user.phone} - {self.get_full_name()}"

    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def is_complete(self):
        """ Check if profile is complete for purchase """
        required_fields = ['first_name', 'last_name', 'province', 'city', 'address', 'postal_code']
        return all(bool(getattr(self, field)) for field in required_fields)

    class Address(models.Model):
        """ Address model for users (if multiple addresses are needed:) """
        user = models.ForeignKey(
            User,
            on_delete=models.CASCADE,
            related_name='addresses',
            verbose_name=_('User')
        )

        title = models.CharField(_('Address Title'), max_length=100)
        first_name = models.CharField(_('First Name'), max_length=100)
        last_name = models.CharField(_('Last Name'), max_length=100)
        phone = models.CharField(_('Phone'), max_length=15, validators=[validate_iranian_mobile])
        province = models.CharField(_('Province'), max_length=100)
        city = models.CharField(_('City'), max_length=100)
        address = models.TextField(_('Address'))
        postal_code = models.CharField(_('Postal Code'), max_length=10)
        is_default = models.BooleanField(_('Default'), default=False)

        created_at = models.DateTimeField(auto_now_add=True)
        updated_at = models.DateTimeField(auto_now=True)

        class Meta:
            verbose_name = _('Address')
            verbose_name_plural = _('Addresses')
            ordering = ['-is_default', '-created_at']

        def __str__(self):
            return f"{self.title} - {self.user.phone}"

class LoginHistory(models.Model):
    """ Login history """
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='login_history'
    )
    ip_address = models.GenericIPAddressField()
    user_agent = models.TextField(blank=True)
    login_at = models.DateTimeField(auto_now_add=True)
    is_successful = models.BooleanField(default=False)

    class Meta:
        verbose_name = _('Login History')
        verbose_name_plural = _('Login Histories')
        ordering = ['-login_at']


class PhoneChangeHistory(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending Verification'),
        ('verified', 'Verified'),
        ('expired', 'Expired'),
        ('cancelled', 'Cancelled'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='phone_change_history'
    )
    old_phone = models.CharField(max_length=15, validators=[validate_iranian_mobile])
    new_phone = models.CharField(max_length=15, validators=[validate_iranian_mobile])
    otp_code = models.CharField(max_length=6)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Phone Number Change History'
        verbose_name_plural = 'Phone Number Change Histories'
        ordering = ['-created_at']

class SMSLog(models.Model):
    """ SMS log """
    phone = models.CharField(max_length=15, validators=[validate_iranian_mobile])
    code = models.CharField(max_length=6)
    ip_address = models.GenericIPAddressField()
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, default='sending')

    class Meta:
        verbose_name = _('SMS Log')
        verbose_name_plural = _('SMS Logs')
        ordering = ['-created_at']


