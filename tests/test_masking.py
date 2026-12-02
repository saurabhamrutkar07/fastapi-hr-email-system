"""
HR emails and phone numbers are shown only to admins (app/core/masking.py).

The leak test signs in as a normal user, sends emails (one of them fails
with an SMTP error that quotes the address), calls every endpoint that
returns contacts or sent emails, and checks that no real address or phone
number appears anywhere in the replies, whatever field it might be in.
"""
import smtplib
from types import SimpleNamespace

from app.core.masking import MASK, can_see_contact_details, hide_in_text, mask
from app.services import send_service
from tests.helpers import headers_for
from tests.test_send import send_body, set_up_sender

PHONE = "9876500077"
EXTRA_EMAIL = "priya.personal@gmail.com"


# ---------------------------------------------------------------- the helper
def test_only_admins_see_contact_details():
    assert can_see_contact_details(SimpleNamespace(role="admin"))
    assert not can_see_contact_details(SimpleNamespace(role="user"))
    assert not can_see_contact_details(SimpleNamespace(role="recruiter"))   # a new role fails closed


def test_mask_keeps_none_and_hides_the_length():
    assert mask("9876543210", True) == "9876543210"
    assert mask("9876543210", False) == MASK
    assert mask("a.very.long.address@example.com", False) == MASK          # same stars for every value
    assert mask(None, False) is None


def test_hide_in_text_finds_the_address_in_any_case():
    error = "{'Priya@Zoho.com': (550, b'No such user')}"
    assert hide_in_text(error, "priya@zoho.com", False) == "{'" + MASK + "': (550, b'No such user')}"
    assert hide_in_text(error, "priya@zoho.com", True) == error


# ---------------------------------------------------------------- contacts
async def add_contact_with_phone(client, who):
    r = await client.post("/hr-contacts/v2/add", headers=headers_for(who), json={
        "name": "Priya Sharma", "email": "priya@zoho.com", "company_name": "Zoho",
        "contact_number": PHONE, "additional_emails": [EXTRA_EMAIL]})
    assert r.status_code == 201
    return r.json()["contact_id"]


async def test_user_sees_names_but_not_emails_or_phones(client, user, admin):
    await add_contact_with_phone(client, admin)
    [contact] = (await client.get("/hr-contacts/v2/list", headers=headers_for(user))).json()
    assert contact["name"] == "Priya Sharma" and contact["company"] == "Zoho"
    assert contact["email"] == MASK and contact["phone"] == MASK
    assert {e["email"] for e in contact["emails"]} == {MASK}
    assert {p["phone"] for p in contact["phones"]} == {MASK}


async def test_admin_sees_everything(client, user, admin):
    await add_contact_with_phone(client, user)
    [contact] = (await client.get("/hr-contacts/v2/list", headers=headers_for(admin))).json()
    assert contact["email"] == "priya@zoho.com" and contact["phone"] == PHONE
    assert EXTRA_EMAIL in {e["email"] for e in contact["emails"]}


async def test_adding_a_known_phone_does_not_reveal_that_contacts_email(client, user, admin):
    await add_contact_with_phone(client, admin)
    # A user who knows only the phone number: the add merges into that contact
    # and the reply describes it, so its email must come back masked
    r = await client.post("/hr-contacts/v2/add", headers=headers_for(user), json={
        "name": "Someone", "email": "guess@example.com", "contact_number": PHONE})
    assert r.json()["merged"] is True
    assert r.json()["email"] == MASK


# ---------------------------------------------------------------- history search
async def test_history_search_matches_emails_only_for_admins(client, user, admin):
    ready = await set_up_sender(client, user)
    await client.post("/email/send", headers=ready["h"], json=send_body(ready, "ok1"))

    by_user = (await client.get("/email/history", headers=ready["h"], params={"q": "priya@zoho"})).json()
    by_admin = (await client.get("/email/history", headers=headers_for(admin), params={"q": "priya@zoho"})).json()

    assert by_user["total"] == 0 and by_user["items"] == []   # no letter-by-letter guessing
    assert by_admin["total"] == 1
    assert by_admin["items"][0]["recipient_email"] == "priya@zoho.com"


# ---------------------------------------------------------------- the leak test
async def test_no_endpoint_leaks_an_hr_email_or_phone_to_a_user(client, user, admin, monkeypatch):
    # A real mail server can quote the address in its own words, and that
    # text is saved as the error; the default fake Gmail doesn't, this one does
    def rejecting_gmail(to_email, subject, body, **kwargs):
        if "refuse" in to_email:
            raise smtplib.SMTPDataError(550, f"5.7.1 Message to <{to_email}> rejected".encode())
    monkeypatch.setattr(send_service, "send_email", rejecting_gmail)

    await add_contact_with_phone(client, admin)
    ready = await set_up_sender(client, user)   # priya (merges into the contact above), rahul, refuse@nowhere.com
    secrets = ["priya@zoho.com", EXTRA_EMAIL, PHONE, "rahul@tcs.com", "refuse@nowhere.com"]
    replies = []

    async def call(method, url, **kwargs):
        r = await client.request(method, url, headers=ready["h"], **kwargs)
        assert r.status_code < 400, (url, r.status_code, r.text)
        replies.append(r.text)
        return r.json()

    await call("GET", "/hr-contacts/v2/list")
    await call("POST", "/email/preview", json={
        "contact_id": ready["contacts"]["ok1"], "template_id": ready["template_id"],
        "sender_profile_id": ready["profile_id"]})
    sent = await call("POST", "/email/send", json=send_body(ready, "ok1", "ok2", "bad"))
    statuses = await call("GET", "/email/status",
                          params={"request_ids": ",".join(item["request_id"] for item in sent["items"])})
    history = await call("GET", "/email/history")
    for item in history["items"]:
        await call("GET", f"/email/history/{item['request_id']}")
    await call("GET", "/email/transactions")
    await call("GET", "/email/last-sent")
    await call("POST", "/hr-contacts/v2/add", json={"name": "Someone", "email": "x@example.com", "contact_number": PHONE})

    # Job openings (Step 15): emailing a job's HRs, the job lists, the tracker, History with the job
    job = (await client.post("/jobs", headers=headers_for(admin), json={"company_name": "Zoho", "title": "Python Developer"})).json()
    await call("POST", "/email/preview", json={
        "contact_id": ready["contacts"]["ok1"], "template_id": ready["template_id"],
        "sender_profile_id": ready["profile_id"], "job_id": job["id"]})
    await call("POST", "/email/send", json={**send_body(ready, "ok1", "bad"), "job_id": job["id"]})
    for tab in ["open", "tracked"]:
        await call("GET", "/jobs", params={"status": tab})
    await call("GET", f"/jobs/{job['id']}")
    await call("PUT", f"/jobs/{job['id']}/my-status", json={"status": "applied"})
    await call("GET", "/email/history", params={"q": "python"})

    everything = "\n".join(replies).lower()
    for secret in secrets:
        assert secret.lower() not in everything, f"{secret} leaked to a normal user"

    # Proof the hard case was covered: the failed email's SMTP error quoted the
    # address, and the user got it with the address masked
    failed = [s for s in statuses if s["status"] == "FAILED"]
    assert len(failed) == 1 and MASK in failed[0]["response_details"]
