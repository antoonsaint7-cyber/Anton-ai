"""Safety gates for browser actions."""
from __future__ import annotations

import re
from dataclasses import dataclass


SENSITIVE_WORDS = re.compile(
    r"\b(register|sign\s*up|create\s+account|join|submit|send|publish|"
    r"delete|remove|purchase|buy|pay|checkout|transfer|withdraw|"
    r"verify|confirm|accept|agree|subscribe|invite|post|comment|"
    r"log\s*in|sign\s*in|authorize)\b",
    re.IGNORECASE,
)
SENSITIVE_FIELDS = re.compile(
    r"(password|passcode|one[- ]?time|otp|verification|security code|"
    r"credit|debit|card|cvv|cvc|bank|payment|phone|mobile|email)",
    re.IGNORECASE,
)
CHALLENGE_MARKERS = re.compile(
    r"(captcha|recaptcha|hcaptcha|cloudflare challenge|"
    r"one[- ]?time password|verification code|security check)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PolicyDecision:
    requires_approval: bool
    reason: str = ""
    handoff_to_user: bool = False


def inspect_page_for_handoff(text: str) -> PolicyDecision:
    if CHALLENGE_MARKERS.search(text or ""):
        return PolicyDecision(
            requires_approval=True,
            reason="The page appears to require a CAPTCHA or verification step. Complete it yourself in the browser.",
            handoff_to_user=True,
        )
    return PolicyDecision(False)


def evaluate_action(
    action: str,
    target_description: str = "",
    value: str = "",
    is_external_navigation: bool = False,
) -> PolicyDecision:
    """Decide whether an action needs a human confirmation."""
    if is_external_navigation:
        return PolicyDecision(True, "This action leaves the website you selected.")

    if action == "navigate":
        return PolicyDecision(False)

    if action == "click" and SENSITIVE_WORDS.search(target_description or ""):
        return PolicyDecision(
            True,
            "This control may submit information, create an account, send content, or change account state.",
        )

    if action == "fill" and (
        SENSITIVE_FIELDS.search(target_description or "")
        or value in {"$site.username", "$site.password"}
    ):
        return PolicyDecision(
            True,
            "This field may contain login or personal information. Confirm before filling it.",
        )

    if action in {"submit", "register", "send", "delete", "pay", "upload"}:
        return PolicyDecision(True, "This action changes account state, uploads a file, or sends information.")

    return PolicyDecision(False)
