def assess_hesabpay_refund_configuration(
    *, environment, refunds_enabled, api_key, merchant_account, success_status, amount_match_mode
):
    """Fail launch-readiness when enabled sandbox refunds cannot execute safely."""
    if not refunds_enabled:
        return True, "Refund execution is intentionally disabled; no refund credentials are required."

    if environment != "sandbox":
        return False, "Refund execution is enabled outside sandbox; this application only permits sandbox refunds."
    if not isinstance(api_key, str) or not api_key.strip():
        return False, "Enabled refunds require a server-side HesabPay API key."
    if not isinstance(merchant_account, str) or not merchant_account.strip():
        return False, "Enabled refunds require the configured merchant receiving account."
    if not isinstance(success_status, str) or not success_status.isdecimal():
        return False, "Enabled refunds require the exact confirmed HesabPay success status."
    if amount_match_mode != "checkout_total":
        return False, "Enabled refunds require HESABPAY_RECEIVED_AMOUNT_MATCH_MODE=checkout_total."

    return True, "Sandbox refund gates, merchant identity, success status, and checkout-total matching are configured."
