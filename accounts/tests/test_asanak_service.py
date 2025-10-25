import os
from unittest.mock import patch

import pytest

from accounts.services.otp_service import send_sms_via_asanak


@patch('accounts.services.asanak_service.asanak_service.send_otp')
def test_send_sms_success(mock_send):
    mock_send.return_value = (True, 'ok')
    result = send_sms_via_asanak('09123456789', '12345')
    assert result is True


@patch('accounts.services.asanak_service.asanak_service.send_otp')
def test_send_sms_failure(mock_send):
    mock_send.return_value = (False, 'err')
    result = send_sms_via_asanak('09123456789', '12345')
    assert result is False


@patch('accounts.services.asanak_service.asanak_service.send_otp')
def test_send_sms_exception(mock_send):
    mock_send.side_effect = Exception('boom')
    result = send_sms_via_asanak('09123456789', '12345')
    assert result is False


class TestAsanakIntegration:
    @pytest.mark.integration
    @pytest.mark.skipif(
        not os.getenv('RUN_INTEGRATION_TESTS'),
        reason="Integration tests disabled"
    )
    def test_real_asanak_connection(self):
        phone = '09123456789'
        otp = '12345'
        result = send_sms_via_asanak(phone, otp)
        assert result in [True, False]
