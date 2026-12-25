"""Salary and TDS (HR part 4, D-051)."""

import email
from datetime import date, datetime
from decimal import Decimal as D
from email import policy
from zoneinfo import ZoneInfo

import pytest

from app.hr import payslip
from app.models.payroll import PayAddition, TdsStatus
from app.payroll.pay import (
    Month,
    YearSoFar,
    employed_days,
    future_pay,
    monthly_tds,
    regular_pay,
    split,
    tds_due_date,
)
from app.payroll.tax import annual_tax
from app.payroll.tax_tables import NoTaxTable, table_for
from tests.support import API, setup_org
from tests.test_employees import _editable, connect_gmail, rows
from tests.test_reimbursements import PORTAL, onboard, sign_in

T = table_for(2026)
TZ = ZoneInfo("Asia/Kolkata")


# --- The arithmetic (the worked examples in the boss's document) ----------------------------


@pytest.mark.parametrize(
    ("gross", "taxable", "total"),
    [
        (540_000, 465_000, 0),  # under the rebate
        (1_200_000, 1_125_000, 0),
        (1_275_000, 1_200_000, 0),  # the edge: 12 lakh taxable, still nil
        (1_285_000, 1_210_000, 10_400),  # marginal relief: 10,000 + 4% cess
        (1_800_000, 1_725_000, 150_800),  # 1,45,000 + 5,800 cess
    ],
)
def test_annual_tax_new_regime(gross, taxable, total):
    tax = annual_tax(D(gross), T)
    assert (tax.taxable, tax.total) == (D(taxable), D(total))


def test_surcharge_has_marginal_relief():
    # Just above 50 lakh taxable: the surcharge is capped at the income above it.
    tax = annual_tax(D(5_100_000), T)  # taxable 50,25,000
    assert tax.slab_tax == D(1_087_500)
    assert tax.surcharge == D(17_500)  # not 10% (1,08,750)
    assert tax.total == D(1_149_200)
    # Far above 2 crore: the full 25%, the new regime's cap.
    big = annual_tax(D(30_000_000), T)
    assert big.surcharge == big.slab_tax * D("0.25")


def test_months_due_dates_and_tables():
    assert Month.parse("2027-01").tax_year == 2026 and Month(2026, 4).tax_year == 2026
    assert tds_due_date(Month(2026, 4)) == date(2026, 5, 7)
    assert tds_due_date(Month(2026, 12)) == date(2027, 1, 7)
    assert tds_due_date(Month(2027, 3)) == date(2027, 4, 30)
    with pytest.raises(NoTaxTable):
        table_for(2040)


def test_pay_pro_rates_and_splits():
    jan = Month(2027, 1)
    assert employed_days(jan, date(2027, 1, 11), None) == 21
    assert regular_pay(D(60000), jan, D(21)) == D(40645)
    assert regular_pay(D(60000), Month(2026, 6), D(28)) == D(56000)  # 2 unpaid days of 30
    assert employed_days(Month(2026, 6), None, date(2026, 6, 15)) == 15
    parts = split(D(56000), D(50), D(20))
    assert (parts.basic, parts.hra, parts.special) == (D(28000), D(11200), D(16800))


def test_monthly_tds_spreads_the_year_and_catches_up():
    april = Month(2026, 4)
    first = monthly_tds(
        table=T,
        month=april,
        this_month_gross=D(150000),
        monthly_gross=D(150000),
        last_day=None,
        so_far=YearSoFar(),
    )
    assert (first.months_left, first.tds) == (12, D(12567))

    # Nothing held in April: May spreads the whole year over 11 months.
    may = monthly_tds(
        table=T,
        month=april.next(),
        this_month_gross=D(150000),
        monthly_gross=D(150000),
        last_day=None,
        so_far=YearSoFar(D(150000), D(0)),
    )
    assert may.tds == D(13709)  # 1,50,800 / 11

    # Twelve months of 12,567 overshoot by 4: March holds the rest exactly.
    march = monthly_tds(
        table=T,
        month=Month(2027, 3),
        this_month_gross=D(150000),
        monthly_gross=D(150000),
        last_day=None,
        so_far=YearSoFar(D(150000) * 11, D(12567) * 11),
    )
    assert march.tds == D(12563)

    # Joining on 1 October at 1.5 lakh: 9 lakh by March, nil after the rebate.
    october = monthly_tds(
        table=T,
        month=Month(2026, 10),
        this_month_gross=D(150000),
        monthly_gross=D(150000),
        last_day=None,
        so_far=YearSoFar(),
    )
    assert october.tds == 0 and october.projected_gross == D(900000)

    # Leaving this month: no months after it, so all that is due is held now.
    leaving = monthly_tds(
        table=T,
        month=Month(2026, 9),
        this_month_gross=D(150000),
        monthly_gross=D(150000),
        last_day=date(2026, 9, 30),
        so_far=YearSoFar(D(750000), D(0)),
    )
    assert leaving.months_left == 1
    assert future_pay(D(150000), Month(2026, 9), date(2026, 9, 30)) == (D(0), 0)


def test_payslip_pdf_says_whether_tds_was_held():
    details = payslip.PayslipDetails(
        organization="Acme Pvt Ltd",
        address=None,
        gstin=None,
        email=None,
        phone=None,
        month_label="April 2026",
        employee_name="Ravi Kumar",
        employee_code="ACM-0001",
        designation="Accountant",
        pan="ABCDE1234F",
        bank_last4="6789",
        days_in_month=30,
        paid_days=D(30),
        unpaid_days=D(0),
        basic=D(75000),
        hra=D(30000),
        special=D(45000),
        additions=[PayAddition(label="Festival bonus", amount=D(5000))],
        gross=D(155000),
        tds=D(0),
        tds_status=TdsStatus.NOT_HELD,
        net=D(155000),
        ytd_gross=D(155000),
        ytd_tds=D(0),
        projected_annual_tax=D(150800),
        tax_table="2026-27",
        currency="INR",
    )
    assert payslip.render(details).startswith(b"%PDF")
    assert "later months" in payslip.tds_line(details)


# --- Running payroll ------------------------------------------------------------------------


@pytest.fixture
def org(client, google):
    org = setup_org(client, google)
    assert client.post(f"{API}/organizations/{org['id']}/spreadsheet").json()["state"] == "ready"
    return org


@pytest.fixture
def base(org):
    return f"{API}/organizations/{org['id']}"


def two_months() -> tuple[Month, Month]:
    """Two months in a row, up to this month, in the same tax year."""
    now = Month.of(datetime.now(TZ).date())
    if now.month == 4:  # April starts a tax year: use February and March before it
        return Month(now.year, 2), Month(now.year, 3)
    return now.previous(), now


def set_salary(client, base, employee_id, gross: str, joining: date):
    current = client.get(f"{base}/employees/{employee_id}").json()
    done = client.put(
        f"{base}/employees/{employee_id}",
        json={
            **_editable(current),
            "monthly_gross": gross,
            "joining_date": joining.isoformat(),
            "version": current["version"],
        },
    )
    assert done.status_code == 200, done.text


def slip_of(detail: dict, name: str) -> dict:
    return next(s for s in detail["payslips"] if s["employee_name"] == name)


def edit(client, base, detail, name, **changes):
    s = slip_of(detail, name)
    body = {
        "version": s["version"],
        "unpaid_days": s["unpaid_days"],
        "additions": s["additions"],
        "tds_mode": s["tds_mode"],
        "tds_reason": s["tds_reason"],
    }
    body.update(changes)
    return client.patch(f"{base}/payroll/{detail['run']['id']}/payslips/{s['id']}", json=body)


def test_payroll_month_by_month(client, google, google_apis, org, base, jobs):
    assert connect_gmail(client, google, org).headers["location"].endswith("connected=gmail")
    jobs()
    hdfc = client.post(
        f"{base}/banking/accounts",
        json={"name": "HDFC Current", "kind": "BANK", "opening_balance": "1000000"},
    ).json()
    m1, m2 = two_months()
    ravi, ravi_code = onboard(client, base)
    asha, _ = onboard(client, base, name="Asha Rao", email_="asha@example.org", phone="98111 22334")
    set_salary(client, base, ravi, "300000", m1.first)
    set_salary(client, base, asha, "40000", date(m1.year, m1.month, 11))
    jobs()  # welcome emails
    sent_before = len(google_apis.gmail_sent)

    # Never a future month.
    future = client.post(f"{base}/payroll", json={"month": str(m2.next())})
    assert future.status_code == 422

    made = client.post(f"{base}/payroll", json={"month": str(m1)})
    assert made.status_code == 201, made.text
    run1 = made.json()
    assert run1["run"]["status"] == "DRAFT" and run1["run"]["employee_count"] == 2
    r, a = slip_of(run1, "Ravi Kumar"), slip_of(run1, "Asha Rao")
    assert r["tds_status"] == "HELD" and D(r["tds"]) > 0
    assert a["tds_status"] == "NIL" and a["tds"] == "0"
    assert D(a["paid_days"]) == m1.days - 10  # joined on the 11th
    assert D(r["basic"]) == D(r["gross"]) / 2  # Basic 50% by default

    # One draft at a time, and months run in order.
    assert client.post(f"{base}/payroll", json={"month": str(m2)}).status_code == 422
    assert client.post(f"{base}/payroll", json={"month": str(m1)}).status_code == 409

    # Not holding TDS needs a reason; then the payslip says so.
    no_reason = edit(client, base, run1, "Ravi Kumar", tds_mode="SKIP")
    assert no_reason.status_code == 422
    skipped = edit(
        client, base, run1, "Ravi Kumar", tds_mode="SKIP", tds_reason="Proof of investments due"
    )
    assert skipped.status_code == 200, skipped.text
    r = slip_of(skipped.json(), "Ravi Kumar")
    assert (r["tds_status"], r["tds"], r["net"]) == ("NOT_HELD", "0", r["gross"])
    assert D(r["tds_computed"]) > 0  # what was due is kept, for the register

    # Unpaid leave and a one-off addition.
    run1 = skipped.json()
    a_before = slip_of(run1, "Asha Rao")
    changed = edit(
        client,
        base,
        run1,
        "Asha Rao",
        unpaid_days="2",
        additions=[{"label": "Joining bonus", "amount": "5000"}],
    )
    assert changed.status_code == 200, changed.text
    a = slip_of(changed.json(), "Asha Rao")
    assert D(a["paid_days"]) == D(a_before["paid_days"]) - 2
    assert D(a["gross"]) == D(regular_pay(D(40000), m1, D(a["paid_days"]))) + 5000
    too_many = edit(client, base, changed.json(), "Asha Rao", unpaid_days="31")
    assert too_many.status_code == 422

    # Approving books the net pay; no TDS was held, so there is no TDS expense.
    run1 = client.post(
        f"{base}/payroll/{run1['run']['id']}/refresh",
        json={"version": changed.json()["run"]["version"]},
    ).json()
    assert slip_of(run1, "Asha Rao")["unpaid_days"] == "2"  # kept by Recalculate
    approved = client.post(
        f"{base}/payroll/{run1['run']['id']}/approve", json={"version": run1["run"]["version"]}
    )
    assert approved.status_code == 200, approved.text
    run1 = approved.json()
    assert run1["run"]["status"] == "APPROVED" and run1["run"]["tds_expense_id"] is None
    salary = client.get(f"{base}/expenses/{run1['run']['salary_expense_id']}").json()
    assert salary["status"] == "APPROVED" and salary["category"] == "Salaries and benefits"
    assert D(salary["total"]) == D(run1["run"]["total_net"])
    assert edit(client, base, run1, "Asha Rao", unpaid_days="0").status_code == 422  # fixed now
    no_tds = client.post(
        f"{base}/payroll/{run1['run']['id']}/challan",
        json={
            "version": run1["run"]["version"],
            "bsr_code": "0510002",
            "challan_serial": "00123",
            "deposit_date": m2.first.isoformat(),
            "amount": "1",
        },
    )
    assert no_tds.status_code == 422

    # Paying it pays from HDFC and emails each payslip.
    paid = client.post(
        f"{base}/payroll/{run1['run']['id']}/pay",
        json={"version": run1["run"]["version"], "account_id": hdfc["id"]},
    )
    assert paid.status_code == 200, paid.text
    assert paid.json()["run"]["status"] == "PAID" and paid.json()["salary_paid"]
    balance = client.get(f"{base}/banking/accounts/{hdfc['id']}").json()["balance"]
    assert D(balance) == D(1000000) - D(run1["run"]["total_net"])
    jobs()
    subjects = [
        email.message_from_bytes(raw, policy=policy.default)["Subject"]
        for raw in google_apis.gmail_sent[sent_before:]
    ]
    assert subjects == [f"Your payslip for {m1.label}"] * 2
    message = email.message_from_bytes(google_apis.gmail_sent[-1], policy=policy.default)
    (attachment,) = list(message.iter_attachments())
    assert attachment.get_content().startswith(b"%PDF")
    detail = client.get(f"{base}/payroll/{run1['run']['id']}").json()
    assert {s["email_status"] for s in detail["payslips"]} == {"SENT"}

    # The next month picks up the tax not held: more than the usual monthly share.
    run2 = client.post(f"{base}/payroll", json={"month": str(m2)}).json()
    r2 = slip_of(run2, "Ravi Kumar")
    assert r2["tds_status"] == "HELD"
    assert D(r2["tds"]) > D(r["tds_computed"])
    assert D(r2["ytd_gross"]) == D(r["gross"]) + D(r2["gross"])
    run2 = client.post(
        f"{base}/payroll/{run2['run']['id']}/approve", json={"version": run2["run"]["version"]}
    ).json()
    tds_expense = client.get(f"{base}/expenses/{run2['run']['tds_expense_id']}").json()
    assert D(tds_expense["total"]) == D(r2["tds"])
    assert tds_expense["payment_status"] == "UNPAID"

    # The challan pays the TDS expense.
    short = client.post(
        f"{base}/payroll/{run2['run']['id']}/challan",
        json={
            "version": run2["run"]["version"],
            "bsr_code": "0510002",
            "challan_serial": "00123",
            "deposit_date": m2.first.isoformat(),
            "amount": "1",
        },
    )
    assert "amount" in short.json()["error"]["details"]["fields"]
    challan = client.post(
        f"{base}/payroll/{run2['run']['id']}/challan",
        json={
            "version": run2["run"]["version"],
            "bsr_code": "0510002",
            "challan_serial": "00123",
            "deposit_date": m2.first.isoformat(),
            "amount": r2["tds"],
            "account_id": hdfc["id"],
        },
    )
    assert challan.status_code == 200, challan.text
    assert challan.json()["tds_paid"] and challan.json()["run"]["challan_serial"] == "00123"
    tds_expense = client.get(f"{base}/expenses/{run2['run']['tds_expense_id']}").json()
    assert tds_expense["payment_status"] == "PAID"

    # The register: who had TDS held, and who did not, month by month.
    reg = client.get(f"{base}/payroll/register", params={"tax_year": m1.tax_year}).json()
    people = {p["employee_name"]: p for p in reg["employees"]}
    assert (people["Ravi Kumar"]["months_held"], people["Ravi Kumar"]["months_not_held"]) == (1, 1)
    assert people["Asha Rao"]["months_nil"] == 2
    assert D(reg["total_deposited"]) == D(r2["tds"])
    skipped_row = next(
        x for x in reg["rows"] if x["employee_name"] == "Ravi Kumar" and x["month"] == str(m1)
    )
    assert skipped_row["tds_reason"] == "Proof of investments due"

    # The sheet shows it too.
    sheet = rows(google_apis, "Payslips")
    assert {x["TDS status"] for x in sheet} == {"HELD", "NOT_HELD", "NIL"}

    # Employees see payslips of paid months only.
    assert sign_in(client, ravi_code).status_code == 200
    mine = client.get(f"{PORTAL}/payslips").json()
    assert [p["month"] for p in mine] == [str(m1)]
    pdf = client.get(f"{PORTAL}/payslips/{mine[0]['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    other = client.get(f"{PORTAL}/payslips/{slip_of(detail, 'Asha Rao')['id']}/pdf")
    assert other.status_code == 404


def test_opening_figures_count_toward_the_year(client, google, org, base):
    m1, _ = two_months()
    ravi, _ = onboard(client, base)
    set_salary(client, base, ravi, "300000", m1.first)
    without = slip_of(client.post(f"{base}/payroll", json={"month": str(m1)}).json(), "Ravi Kumar")
    run = client.get(f"{base}/payroll").json()[0]
    assert (
        client.delete(f"{base}/payroll/{run['id']}", params={"version": run["version"]}).status_code
        == 204
    )

    employee = client.get(f"{base}/employees/{ravi}").json()
    bad = client.put(
        f"{base}/payroll/opening/{ravi}",
        json={
            "version": employee["version"],
            "tax_year": m1.tax_year,
            "gross": "100",
            "tds": "500",
        },
    )
    assert bad.status_code == 422
    opening = client.put(
        f"{base}/payroll/opening/{ravi}",
        json={
            "version": employee["version"],
            "tax_year": m1.tax_year,
            "gross": "600000",
            "tds": "20000",
        },
    )
    assert opening.status_code == 200, opening.text
    assert client.get(f"{base}/employees/{ravi}").json()["opening_gross"] == "600000"

    with_opening = slip_of(
        client.post(f"{base}/payroll", json={"month": str(m1)}).json(), "Ravi Kumar"
    )
    assert D(with_opening["ytd_gross"]) == D(without["ytd_gross"]) + 600000
    assert D(with_opening["projected_annual_gross"]) > D(without["projected_annual_gross"])
