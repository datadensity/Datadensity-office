"""Pilot feedback and the operator's usage report (Phase 12)."""

from app.services.pilot import recent_feedback, usage_report
from tests.support import API, setup_org, sign_in


def test_members_send_feedback_and_the_operator_reads_it(client, google, db):
    org = setup_org(client, google, connect=False)
    url = f"{API}/organizations/{org['id']}/feedback"

    sent = client.post(
        url,
        json={
            "kind": "AI_MISTAKE",
            "message": "  The total on the Acme bill was read as 1,200 instead of 12,000.  ",
            "page": "/documents/abc?tab=lines#x",
        },
    )
    assert sent.status_code == 201, sent.text
    assert (
        client.post(url, json={"kind": "IDEA", "message": "Dark mode for reports"}).status_code
        == 201
    )

    assert client.post(url, json={"kind": "IDEA", "message": "  "}).status_code == 422
    assert client.post(url, json={"kind": "PRAISE", "message": "Lovely"}).status_code == 422
    assert client.post(url, json={"kind": "IDEA", "message": "x" * 4001}).status_code == 422

    lines = db(lambda s: recent_feedback(s, days=30))
    assert [f.kind for f in lines] == ["IDEA", "AI_MISTAKE"]  # newest first
    mistake = lines[1]
    assert mistake.message == "The total on the Acme bill was read as 1,200 instead of 12,000."
    assert mistake.page == "/documents/abc"  # query and fragment dropped
    assert (mistake.organization, mistake.email) == (org["name"], "ada@example.com")

    report = db(lambda s: usage_report(s, days=7))
    assert (report.organizations, report.users, report.active_users) == (1, 1, 1)
    assert report.feedback == {"AI_MISTAKE": 1, "IDEA": 1}


def test_feedback_is_refused_outside_the_organisation(client, google):
    org = setup_org(client, google, connect=False)
    url = f"{API}/organizations/{org['id']}/feedback"
    sign_in(client, google, sub="sub-eve", email="eve@example.com")
    assert client.post(url, json={"kind": "IDEA", "message": "hello there"}).status_code == 404
    client.cookies.clear()
    assert client.post(url, json={"kind": "IDEA", "message": "hello there"}).status_code == 401
