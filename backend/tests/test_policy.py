from app.policy import evaluate_action, inspect_page_for_handoff


def test_safe_page_read_does_not_need_approval():
    decision = evaluate_action("read")
    assert decision.requires_approval is False


def test_account_creation_button_requires_approval():
    decision = evaluate_action("click", target_description="Create account")
    assert decision.requires_approval is True


def test_password_field_requires_approval():
    decision = evaluate_action("fill", target_description="password input", value="example")
    assert decision.requires_approval is True


def test_external_navigation_requires_approval():
    decision = evaluate_action("navigate", is_external_navigation=True)
    assert decision.requires_approval is True


def test_captcha_requires_human_handoff():
    decision = inspect_page_for_handoff("Please complete the CAPTCHA to continue")
    assert decision.handoff_to_user is True
    assert decision.requires_approval is True



def test_file_upload_requires_approval():
    decision = evaluate_action("upload", target_description="file input")
    assert decision.requires_approval is True
