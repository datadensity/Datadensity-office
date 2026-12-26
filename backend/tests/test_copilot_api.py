"""The copilot end to end with a fake model: instruction → draft → the normal
finance API on confirmation; question → records → answer. Nothing is written
by the copilot itself."""

import pytest

from app.copilot.understanding import CopilotUnavailable, Intent, Topic, Understanding
from tests.support import API, setup_org, sign_in


@pytest.fixture
def base(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return f"{API}/organizations/{org['id']}"


def ask(client, base, message="hi", history=None):
    return client.post(f"{base}/copilot", json={"message": message, "history": history or []})


def reading(intent: Intent, **kw) -> Understanding:
    return Understanding(intent=intent, **kw)


def test_requires_a_member(client, google, base):
    client.cookies.clear()
    assert ask(client, base).status_code == 401


def test_instruction_becomes_a_draft_that_the_invoice_api_accepts(client, base, copilot):
    abc = client.post(f"{base}/customers", json={"name": "ABC Technologies"}).json()
    copilot.readings.append(
        reading(
            Intent.CREATE_INVOICE,
            customer_name="ABC Technologies",
            amount="25000",
            currency="INR",
            description="Software development services",
            due_in_days="15",
        )
    )
    history = [{"role": "user", "text": "earlier"}, {"role": "assistant", "text": "reply"}]
    res = ask(client, base, "Create an invoice for ABC Technologies for ₹25,000", history)
    assert res.status_code == 200, res.text
    body = res.json()
    draft = body["draft"]
    assert body["intent"] == "create_invoice" and draft["ready"] and draft["kind"] == "invoice"
    assert draft["values"]["customer_id"] == abc["id"] and draft["totals"]["total"] == "25000.00"

    # The model saw today's date and the organisation, and the conversation so far.
    call = copilot.calls[0]
    assert "base currency is INR" in call["context"] and "Today is" in call["context"]
    assert [t.text for t in call["history"]] == ["earlier", "reply"]

    # Nothing was written until the person confirms through the normal API.
    assert client.get(f"{base}/invoices").json() == []
    invoice = client.post(f"{base}/invoices", json=draft["values"])
    assert invoice.status_code == 201, invoice.text
    assert invoice.json()["total"] == "25000.00" and invoice.json()["status"] == "DRAFT"
    assert invoice.json()["due_date"] == draft["values"]["due_date"]


def test_new_customer_is_created_first_then_the_invoice(client, base, copilot):
    copilot.readings.append(reading(Intent.CREATE_INVOICE, customer_name="Globex", amount="99"))
    draft = ask(client, base).json()["draft"]
    assert draft["new_contact"] == {"kind": "customers", "name": "Globex"}
    customer = client.post(f"{base}/customers", json={"name": "Globex"}).json()
    values = draft["values"] | {"customer_id": customer["id"]}
    assert client.post(f"{base}/invoices", json=values).status_code == 201


def test_expense_and_vendor_drafts_are_accepted(client, base, copilot):
    copilot.readings += [
        reading(Intent.CREATE_VENDOR, vendor_name="Seatwell", payment_terms_days="30"),
        reading(Intent.RECORD_EXPENSE, amount="1180", tax_rate="18", amount_includes_tax="yes"),
    ]
    vendor = ask(client, base).json()["draft"]
    assert client.post(f"{base}/vendors", json=vendor["values"]).status_code == 201
    expense = ask(client, base).json()["draft"]
    created = client.post(f"{base}/expenses", json=expense["values"])
    assert created.status_code == 201, created.text
    assert created.json()["total"] == "1180.00"


def test_update_draft_is_applied_with_put(client, base, copilot):
    customer = client.post(f"{base}/customers", json={"name": "Acme"}).json()
    line = {"description": "Work", "quantity": "2", "unit_price": "50"}
    body = {"customer_id": customer["id"], "issue_date": "2026-12-01", "lines": [line]}
    inv = client.post(f"{base}/invoices", json=body).json()
    copilot.readings.append(
        reading(
            Intent.UPDATE_INVOICE,
            invoice_number=inv["invoice_number"],
            due_date="2027-02-01",
            description="Net 60 agreed",
        )
    )
    draft = ask(client, base).json()["draft"]
    assert draft["ready"] and draft["target_id"] == inv["id"]
    res = client.put(f"{base}/invoices/{inv['id']}", json=draft["values"])
    assert res.status_code == 200, res.text
    updated = res.json()
    assert updated["due_date"] == "2027-02-01" and updated["notes"] == "Net 60 agreed"
    assert updated["total"] == inv["total"]


def test_question_is_answered_from_records(client, base, copilot):
    body = {
        "expense_date": "2026-12-01",
        "category": "Other",
        "lines": [{"description": "Chairs", "unit_price": "500"}],
    }
    assert client.post(f"{base}/expenses", json=body).status_code == 201
    copilot.readings.append(reading(Intent.QUESTION, topic=Topic.OWED_TO_VENDORS))
    copilot.answers.append("You owe INR 500.00 in total.")
    res = ask(client, base, "How much do we owe vendors?").json()
    assert res["reply"] == "You owe INR 500.00 in total."
    assert res["result"]["figures"] == [{"label": "Owed", "currency": "INR", "amount": "500.00"}]
    answer = copilot.calls[-1]
    assert answer["call"] == "answer" and "Owed (INR): 500.00" in answer["findings"]


def test_empty_results_and_lookups_need_no_second_call(client, base, copilot):
    copilot.readings += [
        reading(Intent.QUESTION, topic=Topic.OVERDUE_INVOICES),
        reading(Intent.FIND_RECORDS, topic=Topic.INVOICES, invoice_number="INV-9"),
    ]
    assert ask(client, base).json()["reply"] == "No records found for overdue invoices."
    assert ask(client, base).json()["result"]["count"] == 0
    assert [c["call"] for c in copilot.calls] == ["understand", "understand"]


def test_answer_failure_falls_back_to_the_figures(client, base, copilot):
    line = {"description": "Pens", "unit_price": "7"}
    body = {"expense_date": "2026-12-01", "category": "Other", "lines": [line]}
    assert client.post(f"{base}/expenses", json=body).status_code == 201
    copilot.readings.append(reading(Intent.QUESTION, topic=Topic.OWED_TO_VENDORS))
    copilot.answers.append(CopilotUnavailable("busy"))
    res = ask(client, base).json()
    assert res["reply"].startswith("Owed to vendors: 1 record.") and "INR 7.00" in res["reply"]


def test_unclear_and_unavailable(client, base, copilot):
    copilot.readings += [
        reading(Intent.UNCLEAR, missing="Which customer?"),
        CopilotUnavailable("The AI service is busy."),
    ]
    assert ask(client, base).json()["reply"] == "Which customer?"
    res = ask(client, base)
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "copilot_unavailable"


def test_request_limits(client, base):
    assert ask(client, base, "").status_code == 422
    assert ask(client, base, "x" * 2001).status_code == 422
    many = [{"role": "user", "text": "x"}] * 21
    assert ask(client, base, "hi", many).status_code == 422


# --- Saved chats (D-057) ----------------------------------------------------------------


def test_chats_are_kept_and_continue_from_what_was_said(client, base, copilot):
    copilot.readings += [
        reading(Intent.UNCLEAR, missing="Which customer?"),
        reading(Intent.UNCLEAR, missing="And the amount?"),
    ]
    first = ask(client, base, "Create   an invoice\nplease").json()
    chat_id = first["chat_id"]
    assert chat_id and first["message_id"]

    # The next message continues the chat: the model is shown what was said in
    # it, not what the client sends.
    sent = [{"role": "user", "text": "something else"}]
    second = client.post(
        f"{base}/copilot", json={"message": "For ABC", "chat_id": chat_id, "history": sent}
    ).json()
    assert second["chat_id"] == chat_id
    assert [(t.role, t.text) for t in copilot.calls[1]["history"]] == [
        ("user", "Create   an invoice\nplease"),
        ("assistant", "Which customer?"),
    ]

    (summary,) = client.get(f"{base}/copilot/chats").json()
    assert summary["id"] == chat_id and summary["title"] == "Create an invoice please"
    chat = client.get(f"{base}/copilot/chats/{chat_id}").json()
    assert [(m["role"], m["text"]) for m in chat["messages"]] == [
        ("user", "Create   an invoice\nplease"),
        ("assistant", "Which customer?"),
        ("user", "For ABC"),
        ("assistant", "And the amount?"),
    ]
    assert chat["messages"][1]["reply"]["intent"] == "unclear"
    assert chat["messages"][3]["id"] == second["message_id"]
    assert chat["waiting"] is False

    # A new message without a chat starts another, listed first.
    copilot.readings.append(reading(Intent.UNCLEAR, missing="Yes?"))
    other = ask(client, base, "x" * 120).json()["chat_id"]
    titles = [c["title"] for c in client.get(f"{base}/copilot/chats").json()]
    assert len(titles) == 2 and titles[0].endswith("…") and len(titles[0]) <= 80
    assert client.get(f"{base}/copilot/chats").json()[0]["id"] == other


def test_a_draft_reply_is_kept_with_what_it_became(client, base, copilot):
    client.post(f"{base}/customers", json={"name": "ABC Technologies"})
    copilot.readings.append(
        reading(Intent.CREATE_INVOICE, customer_name="ABC Technologies", amount="100")
    )
    res = ask(client, base, "Invoice ABC for 100").json()
    chat, message = res["chat_id"], res["message_id"]
    kept = client.get(f"{base}/copilot/chats/{chat}").json()["messages"][1]
    assert kept["reply"]["draft"] == res["draft"] and kept["saved"] is None

    url = f"{base}/copilot/chats/{chat}/messages/{message}/saved"
    saved = {"href": "/invoices/abc", "label": "Open invoice", "message": "Draft invoice saved."}
    assert client.put(url, json={"saved": saved}).status_code == 204
    kept = client.get(f"{base}/copilot/chats/{chat}").json()["messages"][1]
    assert kept["saved"] == {**saved, "submit": None, "submitted": False}

    elsewhere = {**saved, "href": "https://example.com"}
    assert client.put(url, json={"saved": elsewhere}).status_code == 422
    question = client.get(f"{base}/copilot/chats/{chat}").json()["messages"][0]["id"]
    asked = f"{base}/copilot/chats/{chat}/messages/{question}/saved"
    assert client.put(asked, json={"saved": saved}).status_code == 404


def test_a_failed_reply_is_kept_and_left_out_of_what_the_model_sees(client, base, copilot):
    copilot.readings += [
        CopilotUnavailable("The AI service is busy."),
        reading(Intent.UNCLEAR, missing="Which customer?"),
    ]
    failed = ask(client, base, "Invoice ABC")
    assert failed.status_code == 503
    (summary,) = client.get(f"{base}/copilot/chats").json()
    assert failed.json()["error"]["details"]["chat_id"] == summary["id"]
    chat = client.get(f"{base}/copilot/chats/{summary['id']}").json()
    assert [(m["role"], m["error_code"]) for m in chat["messages"]] == [
        ("user", None),
        ("error", "copilot_unavailable"),
    ]
    assert chat["messages"][1]["text"] == "The AI service is busy."

    client.post(f"{base}/copilot", json={"message": "again", "chat_id": summary["id"]})
    assert [t.role for t in copilot.calls[1]["history"]] == ["user"]


def test_chats_are_private_and_can_be_deleted(client, google, base, copilot):
    copilot.readings.append(reading(Intent.UNCLEAR, missing="Which customer?"))
    res = ask(client, base, "mine").json()
    chat, message = res["chat_id"], res["message_id"]
    assert client.post(f"{base}/invitations", json={"email": "bob@example.com"}).status_code == 201

    # Another member of the organisation can't see, continue or change it.
    sign_in(client, google, sub="sub-bob", email="bob@example.com")
    assert client.get(f"{base}/copilot/chats").json() == []
    assert client.get(f"{base}/copilot/chats/{chat}").status_code == 404
    assert client.post(f"{base}/copilot", json={"message": "x", "chat_id": chat}).status_code == 404
    saved = {"href": "/invoices", "label": "Open", "message": "Saved."}
    put = client.put(f"{base}/copilot/chats/{chat}/messages/{message}/saved", json={"saved": saved})
    assert put.status_code == 404
    assert client.delete(f"{base}/copilot/chats/{chat}").status_code == 404

    sign_in(client, google)
    assert client.delete(f"{base}/copilot/chats/{chat}").status_code == 204
    assert client.get(f"{base}/copilot/chats/{chat}").status_code == 404
    assert client.get(f"{base}/copilot/chats").json() == []


def test_a_question_without_a_reply_yet_is_being_answered():
    from datetime import timedelta

    from app.db.base import utc_now
    from app.db.models import CopilotChatMessage
    from app.services.copilot_chats import title_of, waiting

    def turn(role: str, minutes_ago: float) -> CopilotChatMessage:
        return CopilotChatMessage(
            role=role, text="t", created_at=utc_now() - timedelta(minutes=minutes_ago)
        )

    assert waiting([turn("user", 0.5)])
    assert not waiting([turn("user", 3)])  # lost: a restart or a dropped connection
    assert not waiting([turn("user", 1), turn("assistant", 0.5)])
    assert not waiting([])
    assert title_of("  short  ") == "short"
