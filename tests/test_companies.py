"""
Companies: one row per real company (app/core/company_names.py).

Every way a contact is saved (add, bulk add, edit, file upload) links it to
a companies row through get_or_create_company, so "TCS", " tcs " and
"TCS Pvt. Ltd." end up as one company with all their contacts.
"""
import asyncio

from sqlalchemy import text

from app.core.company_names import clean_company_name, company_key
from app.database.database import AsyncSessionLocal, engine
from app.database.repositories import get_or_create_company
from tests.helpers import headers_for
from tests.test_contacts import CSV, add, upload


async def companies():
    """{company name: [its contacts' names]}, read straight from the database."""
    async with engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT c.name, h.name FROM companies c "
            "LEFT JOIN hr_contacts_v2 h ON h.company_id = c.id ORDER BY c.id, h.id"
        ))).all()
    result = {}
    for company, contact in rows:
        result.setdefault(company, [])
        if contact:
            result[company].append(contact)
    return result


# ---------------------------------------------------------------- the key
def test_the_same_company_written_differently_gets_one_key():
    spellings = ["TCS", "  tcs ", "TCS Pvt. Ltd.", "Tcs Private Limited", "TCS LTD"]
    assert {company_key(s) for s in spellings} == {"tcs"}
    assert company_key("Johnson & Johnson") == company_key("Johnson and Johnson")


def test_different_companies_keep_different_keys():
    assert company_key("Zoho") != company_key("Zoho India")   # no guessing: a wrong merge is worse
    assert company_key("Limited") == "limited"                # a one-word name is never emptied
    assert company_key("...") == ""                           # nothing left: no company
    assert clean_company_name("  Zoho   Corp ") == "Zoho Corp"
    assert clean_company_name("   ") is None


# ---------------------------------------------------------------- every way a contact is saved
async def test_contacts_with_different_spellings_share_one_company(client, user):
    await add(client, user, {"name": "Priya Sharma", "email": "priya@tcs.com", "company_name": "TCS"})
    await add(client, user, {"name": "Rahul Verma", "email": "rahul@tcs.com", "company_name": "  tcs "})
    await add(client, user, {"name": "Amit Shah", "email": "amit@tcs.com", "company_name": "TCS Pvt. Ltd."})

    # The first spelling names the company
    assert await companies() == {"TCS": ["Priya Sharma", "Rahul Verma", "Amit Shah"]}


async def test_a_contact_without_a_company_makes_no_company(client, user):
    await add(client, user, {"name": "Priya Sharma", "email": "priya@zoho.com"})
    await add(client, user, {"name": "Rahul Verma", "email": "rahul@tcs.com", "company_name": "   "})
    assert await companies() == {}


async def test_bulk_add_links_companies(client, admin):
    r = await client.post("/hr-contacts/v2/bulk-add", headers=headers_for(admin), json={"contacts": [
        {"name": "Priya Sharma", "email": "priya@zoho.com", "company_name": "Zoho"},
        {"name": "Rahul Verma", "email": "rahul@zoho.com", "company_name": "ZOHO"},
    ]})
    assert r.status_code == 201
    assert await companies() == {"Zoho": ["Priya Sharma", "Rahul Verma"]}


async def test_editing_the_company_moves_the_contact(client, user, admin):
    cid = (await add(client, user, {"name": "Priya Sharma", "email": "priya@zoho.com", "company_name": "Zoho"})).json()["contact_id"]
    r = await client.put(f"/hr-contacts/v2/{cid}", headers=headers_for(admin),
                         json={"name": "Priya Sharma", "email": "priya@zoho.com", "company_name": "Infosys Ltd"})
    assert r.status_code == 200
    assert (await companies())["Infosys Ltd"] == ["Priya Sharma"]
    assert (await companies())["Zoho"] == []     # the old company stays, just without her


async def test_file_upload_links_companies(client, admin):
    assert (await upload(client, admin, "contacts.csv", CSV)).status_code == 200
    assert await companies() == {"Zoho": ["Priya Sharma"], "TCS": ["Rahul Verma"]}


# ---------------------------------------------------------------- two saves at the same moment
async def test_a_company_saved_by_another_request_at_the_same_moment_is_reused():
    async with AsyncSessionLocal() as other, AsyncSessionLocal() as ours:
        # Another request has just inserted Infosys but not committed yet,
        # so when we look we find nothing and try to insert it too
        infosys_id = (await other.execute(text(
            "INSERT INTO companies (name, name_key) VALUES ('Infosys', 'infosys') RETURNING id"
        ))).scalar_one()
        ours_saving = asyncio.create_task(get_or_create_company(ours, "Infosys Ltd."))
        await asyncio.sleep(0.5)
        assert not ours_saving.done()   # our insert waits on the unique name_key

        await other.commit()
        # ON CONFLICT DO NOTHING: no duplicate error, we read their row instead
        assert await ours_saving == infosys_id
        await ours.commit()

    assert await companies() == {"Infosys": []}
