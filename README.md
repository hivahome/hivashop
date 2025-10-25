Hivashop

- Sign-up OTP uses Asanak Single SMS API via `accounts/services/asanak_service.py`.
- Configure credentials in `.env`:
  - `ASANAK_USERNAME=...`
  - `ASANAK_PASSWORD=...`
  - `ASANAK_SOURCE=98XXXXXXXXXX` (or set `ASANAK_SOURCE_NUMBER`)

Notes

- Message text matches approved template ID 1685: `کد تایید شما {otp_code}`.
- Ensure your sender number is whitelisted in Asanak panel.
"# hivashop" 
