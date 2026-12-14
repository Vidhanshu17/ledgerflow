import uuid
from dataclasses import dataclass

from .models import PaymentAttempt


@dataclass(frozen=True)
class GatewayChargeResult:
    succeeded: bool
    retryable: bool
    status: str
    gateway_reference: str
    error_message: str = ""


def charge_mock_gateway(
    *,
    invoice_number: str,
    amount_cents: int,
    attempt_number: int,
    simulate_mode: str = PaymentAttempt.SimulateMode.SUCCESS,
) -> GatewayChargeResult:
    """
    Deterministic simulated payment processor:
      - SUCCESS: captures payment immediately on attempt 1.
      - TIMEOUT: simulates transient upstream timeouts on attempts 1 & 2,
                 then recovers and succeeds on attempt 3+.
      - FAIL:    simulates a non-retryable card decline.
    """
    mode = (simulate_mode or PaymentAttempt.SimulateMode.SUCCESS).upper()

    if mode == PaymentAttempt.SimulateMode.FAIL:
        return GatewayChargeResult(
            succeeded=False,
            retryable=False,
            status=PaymentAttempt.Status.FAILED,
            gateway_reference=f"gw_err_{uuid.uuid4().hex[:10]}",
            error_message="Card declined by issuing bank (simulated hard failure).",
        )

    if mode == PaymentAttempt.SimulateMode.TIMEOUT and attempt_number < 3:
        return GatewayChargeResult(
            succeeded=False,
            retryable=True,
            status=PaymentAttempt.Status.TIMEOUT,
            gateway_reference=f"gw_to_{uuid.uuid4().hex[:10]}",
            error_message=f"Upstream gateway read timeout on attempt {attempt_number} (simulated).",
        )

    return GatewayChargeResult(
        succeeded=True,
        retryable=False,
        status=PaymentAttempt.Status.SUCCEEDED,
        gateway_reference=f"gw_ok_{uuid.uuid4().hex[:10]}",
    )
