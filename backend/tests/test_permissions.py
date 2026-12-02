"""Every endpoint that changes data checks the person's role, except a short,
deliberate list. A new endpoint without a role check fails this test until
someone decides: add require_role, or add it to an allow-list below with why."""
from fastapi.routing import APIRoute

from app.main import app

# Anyone, signed in or not: sign-in flows, and inbound calls that carry their
# own proof (Paystack signature, per-channel token, unsubscribe token).
PUBLIC = {
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/invite",  # accepting an invitation: the emailed token is the proof
    "/api/v1/auth/login",
    # Two-step sign-in's code step: the password-checked step token is the proof.
    "/api/v1/auth/mfa/email",
    "/api/v1/auth/mfa/verify",
    "/api/v1/auth/logout",
    "/api/v1/auth/refresh",
    "/api/v1/auth/register",
    "/api/v1/auth/reset-password",
    "/api/v1/auth/verify-email",
    "/api/v1/public/channels/{token}/sms",
    "/api/v1/public/channels/{token}/whatsapp",
    "/api/v1/public/contact",
    "/api/v1/public/visit",  # a public page view: stores only page, source and device, rate-limited
    "/api/v1/public/inbound/email",
    "/api/v1/public/m/u/{token}",
    "/api/v1/public/m/c/{token}/{answer}",  # a prospect answering their one-time invite (random token)
    "/api/v1/public/meetings/{token}",  # signed, revision-specific attendee response
    "/api/v1/public/quotes/accept/{token}",  # purpose-limited signed quote acceptance token
    "/api/v1/public/paystack/webhook",
    "/api/v1/public/pay/{token}",  # signed invoice pay link: can only pay what is still owed
    # A subcontractor's private link (random 43-character token, revocable):
    # answers and progress on their own jobs only, rate-limited.
    # Subcontractors: signing in, then their session (checked by _signed_in).
    "/api/v1/public/sub/sign-in/start",
    "/api/v1/public/sub/sign-in/verify",
    "/api/v1/public/sub/sign-out",
    "/api/v1/public/sub/jobs/{job_id}/accept",
    "/api/v1/public/sub/jobs/{job_id}/decline",
    "/api/v1/public/sub/jobs/{job_id}/updates",
    "/api/v1/public/sub/jobs/{job_id}/done",
    "/api/v1/public/sub/tasks/{task_id}/done",
    "/api/v1/public/channels/{token}/payments",  # the company's Paystack webhook, signed with its own key
}
# Any signed-in person, viewers too: their own profile, asking YGT for help,
# talking to colleagues, and a preview that saves nothing.
ANY_SIGNED_IN = {
    # Everyone looks after their own sign-in: two-step and their devices.
    "/api/v1/auth/mfa/setup",
    "/api/v1/auth/mfa/enable",
    "/api/v1/auth/mfa/recovery-codes",
    "/api/v1/auth/mfa/disable",
    "/api/v1/auth/devices/{device_id}",
    "/api/v1/auth/devices/sign-out-others",
    "/api/v1/auth/me",
    "/api/v1/auth/verify-email/resend",
    "/api/v1/auth/delete-account",  # anyone can delete their own account (app stores require it)
    # Their own bell and their own phones/computers (viewers get reminders too).
    "/api/v1/notifications/read",
    "/api/v1/notifications/push",
    "/api/v1/notifications/push/remove",
    "/api/v1/notifications/test",
    "/api/v1/bookings",
    "/api/v1/bookings/{booking_id}/cancel",
    "/api/v1/marketing/audience/preview",
    "/api/v1/support/tickets",
    "/api/v1/support/tickets/submit",  # same support access, with files included atomically
    "/api/v1/support/tickets/{ticket_id}/close",
    "/api/v1/support/tickets/{ticket_id}/messages",
    "/api/v1/team-chat/channels/{channel_id}/messages",
    # Viewers chat too; changing a message is checked against its author.
    "/api/v1/team-chat/channels/{channel_id}/messages/files",
    "/api/v1/team-chat/messages/{message_id}",
    "/api/v1/team-chat/messages/{message_id}/reactions",
}


def _dependency_names(dependant, names: set[str]) -> set[str]:
    for dep in dependant.dependencies:
        names.add(getattr(dep.call, "__qualname__", repr(dep.call)))
        _dependency_names(dep, names)
    return names


def test_every_data_changing_endpoint_checks_the_role():
    unchecked = []
    for route in app.routes:
        if not isinstance(route, APIRoute) or not (route.methods - {"GET", "HEAD", "OPTIONS"}):
            continue
        names = _dependency_names(route.dependant, set())
        # require_cost_access: costs and bills, by the account owner's say.
        # require_invoice_correction: managers, or staff an admin trusts.
        if any(n.startswith(("require_role", "require_cost_access", "require_invoice_correction")) or "require_platform_admin" in n for n in names):
            continue
        if route.path in PUBLIC:
            continue
        if route.path in ANY_SIGNED_IN and any("get_current_user" in n for n in names):
            continue
        unchecked.append(f"{','.join(sorted(route.methods))} {route.path}")
    assert unchecked == [], "No role check on: " + "; ".join(unchecked)
