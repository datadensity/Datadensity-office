"""Response shapes for payroll (D-051). Request bodies are the service inputs."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from app.models.payroll import PayAddition, PayrollRun, PayrollStatus, Payslip, TdsMode, TdsStatus
from app.payroll.pay import Month
from app.services.hr.payroll import RunView, TdsRegister


class RunOut(BaseModel):
    id: UUID
    version: int
    status: PayrollStatus
    month: str
    month_label: str
    tax_year: int
    employee_count: int
    total_gross: Decimal
    total_tds: Decimal
    total_net: Decimal
    currency: str
    tds_due_date: date
    approved_at: datetime | None
    approved_by: str | None
    salary_expense_id: UUID | None
    tds_expense_id: UUID | None
    paid_at: datetime | None
    payment_reference: str | None
    challan_bsr_code: str | None
    challan_serial: str | None
    challan_date: date | None
    challan_amount: Decimal | None
    challan_recorded_at: datetime | None
    note: str | None
    created_at: datetime

    @classmethod
    def of(cls, r: PayrollRun) -> "RunOut":
        data = r.model_dump()
        return cls(
            **{k: data[k] for k in cls.model_fields if k in data},
            month_label=Month.parse(r.month).label,
        )


class PayslipOut(BaseModel):
    id: UUID
    version: int
    run_id: UUID
    month: str
    employee_id: UUID
    employee_code: str
    employee_name: str
    designation: str | None
    monthly_gross: Decimal
    days_in_month: int
    employed_days: int
    unpaid_days: Decimal
    paid_days: Decimal
    basic: Decimal
    hra: Decimal
    special: Decimal
    additions: list[PayAddition]
    gross: Decimal
    tds_computed: Decimal
    tds_mode: TdsMode
    tds_reason: str | None
    tds: Decimal
    tds_status: TdsStatus
    net: Decimal
    ytd_gross: Decimal
    ytd_tds: Decimal
    projected_annual_gross: Decimal
    projected_annual_tax: Decimal
    months_left: int
    tax_table: str
    email_status: str | None
    email_error: str | None
    emailed_at: datetime | None

    @classmethod
    def of(cls, s: Payslip) -> "PayslipOut":
        data = s.model_dump()
        return cls(**{k: data[k] for k in cls.model_fields if k in data})


class SkippedOut(BaseModel):
    employee_id: UUID
    employee_code: str
    name: str
    reason: str


class RunDetailOut(BaseModel):
    run: RunOut
    payslips: list[PayslipOut]
    skipped: list[SkippedOut]
    salary_paid: bool
    tds_paid: bool

    @classmethod
    def of(cls, v: RunView) -> "RunDetailOut":
        return cls(
            run=RunOut.of(v.run),
            payslips=[PayslipOut.of(s) for s in v.payslips],
            skipped=[
                SkippedOut(
                    employee_id=k.employee_id,
                    employee_code=k.employee_code,
                    name=k.name,
                    reason=k.reason,
                )
                for k in v.skipped
            ],
            salary_paid=v.salary_paid,
            tds_paid=v.tds_paid,
        )


class RegisterRowOut(BaseModel):
    month: str
    month_label: str
    payslip_id: UUID
    employee_id: UUID
    employee_code: str
    employee_name: str
    pan: str | None
    gross: Decimal
    tds_computed: Decimal
    tds: Decimal
    tds_status: TdsStatus
    tds_reason: str | None
    challan_bsr_code: str | None
    challan_serial: str | None
    challan_date: date | None


class RegisterEmployeeOut(BaseModel):
    """One employee's year: what was paid and held, and the months without TDS."""

    employee_id: UUID
    employee_code: str
    employee_name: str
    pan: str | None
    gross: Decimal
    tds: Decimal
    months_held: int
    months_not_held: int  # tax was due but a manager chose not to hold it
    months_nil: int


class RegisterOut(BaseModel):
    tax_year: int
    label: str
    currency: str
    total_gross: Decimal
    total_tds: Decimal
    total_deposited: Decimal
    rows: list[RegisterRowOut]
    employees: list[RegisterEmployeeOut]

    @classmethod
    def of(cls, reg: TdsRegister, currency: str) -> "RegisterOut":
        rows = []
        people: dict[UUID, RegisterEmployeeOut] = {}
        for r in reg.rows:
            s, run = r.payslip, r.run
            rows.append(
                RegisterRowOut(
                    month=s.month,
                    month_label=Month.parse(s.month).label,
                    payslip_id=s.id,
                    employee_id=s.employee_id,
                    employee_code=s.employee_code,
                    employee_name=s.employee_name,
                    pan=s.pan,
                    gross=s.gross,
                    tds_computed=s.tds_computed,
                    tds=s.tds,
                    tds_status=s.tds_status,
                    tds_reason=s.tds_reason,
                    challan_bsr_code=run.challan_bsr_code,
                    challan_serial=run.challan_serial,
                    challan_date=run.challan_date,
                )
            )
            p = people.get(s.employee_id) or RegisterEmployeeOut(
                employee_id=s.employee_id,
                employee_code=s.employee_code,
                employee_name=s.employee_name,
                pan=s.pan,
                gross=Decimal(0),
                tds=Decimal(0),
                months_held=0,
                months_not_held=0,
                months_nil=0,
            )
            people[s.employee_id] = p.model_copy(
                update={
                    "employee_name": s.employee_name,
                    "pan": s.pan or p.pan,
                    "gross": p.gross + s.gross,
                    "tds": p.tds + s.tds,
                    "months_held": p.months_held + (s.tds_status == TdsStatus.HELD),
                    "months_not_held": p.months_not_held + (s.tds_status == TdsStatus.NOT_HELD),
                    "months_nil": p.months_nil + (s.tds_status == TdsStatus.NIL),
                }
            )
        return cls(
            tax_year=reg.tax_year,
            label=reg.label,
            currency=currency,
            total_gross=sum((r.gross for r in rows), Decimal(0)),
            total_tds=sum((r.tds for r in rows), Decimal(0)),
            total_deposited=sum((run.challan_amount or Decimal(0) for run in reg.runs), Decimal(0)),
            rows=rows,
            employees=sorted(people.values(), key=lambda p: p.employee_code),
        )


class PortalPayslipOut(BaseModel):
    """A paid payslip as its employee sees it."""

    id: UUID
    month: str
    month_label: str
    gross: Decimal
    tds: Decimal
    tds_status: TdsStatus
    net: Decimal

    @classmethod
    def of(cls, s: Payslip) -> "PortalPayslipOut":
        return cls(
            id=s.id,
            month=s.month,
            month_label=Month.parse(s.month).label,
            gross=s.gross,
            tds=s.tds,
            tds_status=s.tds_status,
            net=s.net,
        )
