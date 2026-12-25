"""Payroll for owners and admins (D-051).

One run per month, in order, never for a future month:

- create: works out a payslip for everyone on the rolls that month (pay,
  components, TDS). Inputs HR can change in the draft: unpaid leave days,
  one-off additions, and the TDS decision (hold what was worked out, hold a
  different amount, or hold nothing, the last two with a reason).
- refresh: works the draft out again from the current employee records,
  keeping what HR entered (a salary changed, someone added or leaving).
- approve: books two approved expenses, both "Salaries and benefits": net
  pay owed to staff, and the TDS owed to the government (idempotency keys
  "payroll:<run>:net" / ":tds", so a retry never books twice).
- pay: pays the net-pay expense from a bank or cash account, marks the run
  PAID and queues an email with the payslip to each employee.
- record_challan: the TDS deposit (BSR code, serial, date, amount); pays
  the TDS expense.

Each month's TDS = (the year's projected tax - TDS held so far) / months
left. "So far" counts earlier runs of the tax year and the employee's opening
figures, so tax not held in one month is picked up in the next.
"""

import builtins
import logging
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.core.errors import (
    ConflictError,
    DomainValidationError,
    NotFoundError,
    PermissionDeniedError,
)
from app.db.base import utc_now
from app.hr.profile import HrProfile
from app.jobs.queue import JobQueue
from app.models.employees import Employee, EmployeeStatus
from app.models.expenses import Expense, ExpenseStatus, PaymentStatus
from app.models.payroll import (
    PayAddition,
    PayrollRun,
    PayrollStatus,
    Payslip,
    TdsMode,
    TdsStatus,
)
from app.payroll.pay import (
    Month,
    YearSoFar,
    employed_days,
    monthly_tds,
    regular_pay,
    split,
    tds_due_date,
)
from app.payroll.tax import ZERO
from app.payroll.tax_tables import NoTaxTable, TaxTable, table_for
from app.services.finance.context import FinanceContext
from app.services.finance.expenses import ExpenseInput, ExpenseService, PaymentStatusInput
from app.services.finance.inputs import LineIn
from app.services.hr.inputs import (
    ChallanInput,
    OpeningInput,
    PayInput,
    PayslipInput,
    RunApproveInput,
)

logger = logging.getLogger(__name__)

PAYSLIP_EMAIL = "payslip_email"
SALARY_CATEGORY = "Salaries and benefits"
TAX_DEPARTMENT = "Income Tax Department"
MAX_PAYSLIPS = 200  # the most lines one expense holds


@dataclass(frozen=True)
class Skipped:
    """Someone on the employee list who is not in this month's run, and why."""

    employee_id: uuid.UUID
    employee_code: str
    name: str
    reason: str


@dataclass(frozen=True)
class RunView:
    run: PayrollRun
    payslips: list[Payslip]
    skipped: list[Skipped]  # worked out for drafts only
    salary_paid: bool  # the net-pay expense is paid (here or from Expenses)
    tds_paid: bool  # the TDS expense is paid (or there is no TDS)


@dataclass(frozen=True)
class RegisterRow:
    """One employee's TDS for one month of the tax year."""

    payslip: Payslip
    run: PayrollRun


@dataclass(frozen=True)
class TdsRegister:
    tax_year: int
    label: str  # "2026-27"
    runs: list[PayrollRun]  # approved or paid, oldest first
    rows: list[RegisterRow]  # by month, then employee code


@dataclass(frozen=True)
class Inputs:
    """What HR entered on a payslip; kept when the draft is worked out again."""

    unpaid_days: Decimal = ZERO
    additions: tuple[PayAddition, ...] = ()
    tds_mode: TdsMode = TdsMode.AUTO
    tds_amount: Decimal | None = None
    tds_reason: str | None = None

    @classmethod
    def of(cls, s: Payslip) -> "Inputs":
        return cls(
            unpaid_days=s.unpaid_days,
            additions=tuple(s.additions),
            tds_mode=s.tds_mode,
            tds_amount=s.tds if s.tds_mode == TdsMode.CUSTOM else None,
            tds_reason=s.tds_reason,
        )


def queue_payslip_email(queue: JobQueue, organization_id: uuid.UUID, payslip_id: uuid.UUID):
    return queue.enqueue(
        PAYSLIP_EMAIL,
        {"payslip_id": str(payslip_id)},
        organization_id=organization_id,
        dedupe_key=f"payslip-email:{payslip_id}",
    )


def why_not_in(e: Employee, m: Month) -> str | None:
    """None when the employee is paid in month `m`; else the reason they are not."""
    if e.status == EmployeeStatus.INVITED:
        return "Onboarding not finished"
    if not e.monthly_gross:
        return "No monthly salary set"
    if e.joining_date is None:
        return "No joining date"
    if e.joining_date > m.last:
        return "Joins after this month"
    if e.last_working_day and e.last_working_day < m.first:
        return "Left before this month"
    return None


def tds_status(computed: Decimal, held: Decimal) -> TdsStatus:
    if held > 0:
        return TdsStatus.HELD
    return TdsStatus.NOT_HELD if computed > 0 else TdsStatus.NIL


def work_out(
    e: Employee,
    m: Month,
    run_id: uuid.UUID,
    table: TaxTable,
    profile: HrProfile,
    so_far: YearSoFar,
    inputs: Inputs,
    *,
    keep: Payslip | None = None,
) -> Payslip:
    """One employee's payslip for month `m`. Pure."""
    assert e.monthly_gross is not None and e.joining_date is not None
    on_rolls = employed_days(m, e.joining_date, e.last_working_day)
    if inputs.unpaid_days > on_rolls:
        raise DomainValidationError(
            f"{e.name} was on the rolls for {on_rolls} days this month, so unpaid leave "
            "can't be more than that.",
            details={"fields": {"unpaid_days": f"At most {on_rolls}"}},
        )
    paid = Decimal(on_rolls) - inputs.unpaid_days
    regular = regular_pay(e.monthly_gross, m, paid)
    parts = split(regular, Decimal(profile.basic), Decimal(profile.hra))
    extra = sum((a.amount for a in inputs.additions), ZERO)
    gross = regular + extra
    working = monthly_tds(
        table=table,
        month=m,
        this_month_gross=gross,
        monthly_gross=e.monthly_gross,
        last_day=e.last_working_day,
        so_far=so_far,
    )
    if inputs.tds_mode == TdsMode.SKIP:
        held = ZERO
    elif inputs.tds_mode == TdsMode.CUSTOM:
        held = inputs.tds_amount or ZERO
        if held > gross:
            raise DomainValidationError(
                f"TDS for {e.name} can't be more than this month's pay.",
                details={"fields": {"tds_amount": "More than the month's pay"}},
            )
    else:
        held = working.tds
    record = Payslip(
        organization_id=e.organization_id,
        run_id=run_id,
        month=str(m),
        employee_id=e.id,
        employee_code=e.employee_code,
        employee_name=e.name,
        designation=e.designation,
        pan=e.pan,
        monthly_gross=e.monthly_gross,
        days_in_month=m.days,
        employed_days=on_rolls,
        unpaid_days=inputs.unpaid_days,
        paid_days=paid,
        basic=parts.basic,
        hra=parts.hra,
        special=parts.special,
        additions=list(inputs.additions),
        gross=gross,
        tds_computed=working.tds,
        tds_mode=inputs.tds_mode,
        tds_reason=inputs.tds_reason if inputs.tds_mode != TdsMode.AUTO else None,
        tds=held,
        tds_status=tds_status(working.tds, held),
        net=gross - held,
        ytd_gross=so_far.gross + gross,
        ytd_tds=so_far.tds + held,
        projected_annual_gross=working.projected_gross,
        projected_annual_tax=working.tax.total,
        months_left=working.months_left,
        tax_table=table.label,
    )
    if keep is not None:
        record = record.model_copy(
            update={"id": keep.id, "version": keep.version, "created_at": keep.created_at}
        )
    return record


def totals(run: PayrollRun, slips: list[Payslip]) -> PayrollRun:
    return run.model_copy(
        update={
            "employee_count": len(slips),
            "total_gross": sum((s.gross for s in slips), ZERO),
            "total_tds": sum((s.tds for s in slips), ZERO),
            "total_net": sum((s.net for s in slips), ZERO),
        }
    )


class PayrollService:
    def __init__(
        self,
        ctx: FinanceContext,
        queue: JobQueue,
        profile: HrProfile,
        *,
        acted_by: str,
    ) -> None:
        self._ctx = ctx
        self._queue = queue
        self._profile = profile
        self._by = acted_by
        self._org = ctx.organization_id

    # --- Reading ----------------------------------------------------------------------

    async def list(self) -> builtins.list[PayrollRun]:
        self._require_manager()
        runs = await self._ctx.payroll_runs.list(self._org)
        return sorted(runs, key=lambda r: r.month, reverse=True)

    async def get(self, run_id: uuid.UUID) -> RunView:
        self._require_manager()
        run = await self._ctx.payroll_runs.get(self._org, run_id)
        return await self._view(run)

    async def payslip(self, payslip_id: uuid.UUID) -> Payslip:
        self._require_manager()
        return await self._ctx.payslips.get(self._org, payslip_id)

    async def employee_or_none(self, employee_id: uuid.UUID) -> Employee | None:
        self._require_manager()
        try:
            return await self._ctx.employees.get(self._org, employee_id)
        except NotFoundError:
            return None

    def today(self) -> date:
        return self._ctx.today()

    async def register(self, tax_year: int) -> TdsRegister:
        """Who had TDS held, and who did not, month by month (D-051)."""
        self._require_manager()
        runs = sorted(
            (
                r
                for r in await self._ctx.payroll_runs.list(self._org)
                if r.tax_year == tax_year and r.status != PayrollStatus.DRAFT
            ),
            key=lambda r: r.month,
        )
        by_id = {r.id: r for r in runs}
        rows = [
            RegisterRow(s, by_id[s.run_id])
            for s in await self._ctx.payslips.list(self._org)
            if s.run_id in by_id
        ]
        rows.sort(key=lambda r: (r.run.month, r.payslip.employee_code))
        return TdsRegister(tax_year, f"{tax_year}-{(tax_year + 1) % 100:02d}", runs, rows)

    # --- The draft --------------------------------------------------------------------

    async def create(self, month_text: str) -> RunView:
        self._require_manager()
        m = Month.parse(month_text)
        if Month.of(self._ctx.today()) < m:
            raise DomainValidationError(
                "Payroll can't be run for a future month.",
                details={"fields": {"month": "A future month"}},
            )
        table = self._table(m)
        async with self._ctx.lock(self._org):
            runs = await self._ctx.payroll_runs.list(self._org)
            if any(r.month == str(m) for r in runs):
                raise ConflictError(f"Payroll for {m.label} already exists.")
            if runs:
                latest = max(runs, key=lambda r: r.month)
                if latest.status == PayrollStatus.DRAFT:
                    raise DomainValidationError(
                        f"Approve or delete the {Month.parse(latest.month).label} draft first."
                    )
                expected = Month.parse(latest.month).next()
                if m != expected:
                    raise DomainValidationError(
                        f"Payroll runs month by month: the next one is {expected.label}.",
                        details={"fields": {"month": f"Next is {expected}"}},
                    )
            run = PayrollRun(
                organization_id=self._org,
                month=str(m),
                tax_year=m.tax_year,
                currency=self._ctx.base_currency,
                tds_due_date=tds_due_date(m),
            )
            slips, _ = await self._work_out_all(run, m, table, {})
            if not slips:
                raise DomainValidationError(
                    f"No one is on the rolls in {m.label}. Check joining dates and salaries."
                )
            run = await self._ctx.payroll_runs.create(totals(run, slips))
            await self._ctx.payslips.create_many(slips)
        logger.info(
            "payroll drafted",
            extra={"organization_id": str(self._org), "run_id": str(run.id), "month": str(m)},
        )
        return await self._view(run)

    async def edit_payslip(
        self, run_id: uuid.UUID, payslip_id: uuid.UUID, data: PayslipInput
    ) -> RunView:
        self._require_manager()
        async with self._ctx.lock(self._org):
            run = await self._draft(run_id)
            slip = await self._ctx.payslips.get(self._org, payslip_id)
            if slip.run_id != run.id:
                raise NotFoundError("No such payslip in this run.")
            if slip.version != data.version:
                raise ConflictError(
                    "This payslip changed since you opened it. Reload and try again.",
                    details={"current_version": slip.version},
                )
            m = Month.parse(run.month)
            employee = await self._ctx.employees.get(self._org, slip.employee_id)
            if why_not_in(employee, m):
                raise DomainValidationError(
                    f"{employee.name}'s record changed. Press Recalculate to update the draft."
                )
            inputs = Inputs(
                unpaid_days=data.unpaid_days,
                additions=tuple(
                    PayAddition(label=a.label, amount=a.amount) for a in data.additions
                ),
                tds_mode=data.tds_mode,
                tds_amount=data.tds_amount,
                tds_reason=data.tds_reason,
            )
            so_far = await self._so_far(m, run.id, [employee])
            new = work_out(
                employee,
                m,
                run.id,
                self._table(m),
                self._profile,
                so_far.get(employee.id, YearSoFar()),
                inputs,
                keep=slip,
            )
            await self._ctx.payslips.update(new, expected_version=slip.version)
            slips = await self._slips(run.id)
            run = await self._ctx.payroll_runs.update(
                totals(run, slips), expected_version=run.version
            )
        return await self._view(run)

    async def refresh(self, run_id: uuid.UUID, version: int) -> RunView:
        """Work the draft out again from the current employee records."""
        self._require_manager()
        async with self._ctx.lock(self._org):
            run = await self._draft(run_id)
            self._check_version(run, version)
            m = Month.parse(run.month)
            old = await self._slips(run.id)
            kept = {s.employee_id: Inputs.of(s) for s in old}
            slips, _ = await self._work_out_all(run, m, self._table(m), kept)
            if not slips:
                raise DomainValidationError(f"No one is on the rolls in {m.label} any more.")
            await self._ctx.payslips.delete_many(self._org, [s.id for s in old])
            await self._ctx.payslips.create_many(slips)
            run = await self._ctx.payroll_runs.update(totals(run, slips), expected_version=version)
        return await self._view(run)

    async def delete(self, run_id: uuid.UUID, version: int) -> None:
        self._require_manager()
        async with self._ctx.lock(self._org):
            run = await self._draft(run_id)
            self._check_version(run, version)
            slips = await self._slips(run.id)
            await self._ctx.payslips.delete_many(self._org, [s.id for s in slips])
            await self._ctx.payroll_runs.delete_many(self._org, [run.id])

    # --- Approve, pay, challan --------------------------------------------------------

    async def approve(self, run_id: uuid.UUID, data: RunApproveInput) -> RunView:
        self._require_manager()
        run = await self._draft(run_id)
        self._check_version(run, data.version)
        slips = await self._slips(run.id)
        if not slips:
            raise DomainValidationError("This run has no payslips.")
        if len(slips) > MAX_PAYSLIPS:
            raise DomainValidationError(f"A run can hold at most {MAX_PAYSLIPS} payslips.")
        m = Month.parse(run.month)
        # The expenses first (idempotent), then the run: a retry finds the same expenses.
        salary = await self._book(
            run,
            "net",
            f"Salaries for {m.label}: net pay",
            [s for s in slips if s.net > 0],
            lambda s: s.net,
            payee="Employees",
        )
        tds = None
        if run.total_tds > 0:
            tds = await self._book(
                run,
                "tds",
                f"TDS on salaries for {m.label}: due to the government by "
                f"{run.tds_due_date:%d %B %Y}",
                [s for s in slips if s.tds > 0],
                lambda s: s.tds,
                payee=TAX_DEPARTMENT,
            )
        async with self._ctx.lock(self._org):
            current = await self._ctx.payroll_runs.get(self._org, run_id)
            self._check_version(current, data.version)
            saved = await self._ctx.payroll_runs.update(
                current.model_copy(
                    update={
                        "status": PayrollStatus.APPROVED,
                        "approved_at": utc_now(),
                        "approved_by": self._by,
                        "salary_expense_id": salary.id if salary else None,
                        "tds_expense_id": tds.id if tds else None,
                        "note": data.note,
                    }
                ),
                expected_version=data.version,
            )
        logger.info(
            "payroll approved", extra={"organization_id": str(self._org), "run_id": str(run_id)}
        )
        return await self._view(saved)

    async def pay(self, run_id: uuid.UUID, data: PayInput) -> RunView:
        self._require_manager()
        run = await self._ctx.payroll_runs.get(self._org, run_id)
        self._check_version(run, data.version)
        if run.status != PayrollStatus.APPROVED:
            raise DomainValidationError(
                "Approve the payroll before paying it."
                if run.status == PayrollStatus.DRAFT
                else "This payroll is already paid."
            )
        m = Month.parse(run.month)
        if run.salary_expense_id:
            expense = await self._ctx.expenses.get(self._org, run.salary_expense_id)
            if expense.payment_status != PaymentStatus.PAID:
                await ExpenseService(self._ctx).set_payment_status(
                    expense.id,
                    PaymentStatusInput(
                        payment_status=PaymentStatus.PAID,
                        version=expense.version,
                        account_id=data.account_id,
                        payment_date=data.payment_date,
                        reference=data.reference or f"Salaries {m}",
                    ),
                )
        slips = await self._slips(run.id)
        # Emails are queued before the run is saved (SQLite: one writer at a time).
        for s in slips:
            await queue_payslip_email(self._queue, self._org, s.id)
        async with self._ctx.lock(self._org):
            current = await self._ctx.payroll_runs.get(self._org, run_id)
            self._check_version(current, data.version)
            saved = await self._ctx.payroll_runs.update(
                current.model_copy(
                    update={
                        "status": PayrollStatus.PAID,
                        "paid_at": utc_now(),
                        "payment_reference": data.reference,
                    }
                ),
                expected_version=data.version,
            )
        return await self._view(saved)

    async def resend_payslip(self, payslip_id: uuid.UUID) -> Payslip:
        self._require_manager()
        slip = await self._ctx.payslips.get(self._org, payslip_id)
        run = await self._ctx.payroll_runs.get(self._org, slip.run_id)
        if run.status != PayrollStatus.PAID:
            raise DomainValidationError("Payslips are emailed once the payroll is paid.")
        await self._queue.enqueue(
            PAYSLIP_EMAIL,
            {"payslip_id": str(slip.id)},
            organization_id=self._org,
            dedupe_key=f"payslip-email:{slip.id}:{utc_now().isoformat()}",
        )
        async with self._ctx.lock(self._org):
            current = await self._ctx.payslips.get(self._org, payslip_id)
            return await self._ctx.payslips.update(
                current.model_copy(update={"email_status": "PENDING", "email_error": None}),
                expected_version=current.version,
            )

    async def record_challan(self, run_id: uuid.UUID, data: ChallanInput) -> RunView:
        self._require_manager()
        run = await self._ctx.payroll_runs.get(self._org, run_id)
        self._check_version(run, data.version)
        if run.status == PayrollStatus.DRAFT:
            raise DomainValidationError("Approve the payroll before recording the TDS challan.")
        if run.total_tds <= 0 or not run.tds_expense_id:
            raise DomainValidationError(
                "No TDS was held this month, so there is nothing to deposit."
            )
        if run.challan_recorded_at:
            raise DomainValidationError("The challan for this month is already recorded.")
        problems: dict[str, str] = {}
        if data.amount < run.total_tds:
            problems["amount"] = f"Less than the TDS held ({run.total_tds:,.2f})"
        if data.deposit_date > self._ctx.today():
            problems["deposit_date"] = "Can't be in the future"
        if data.deposit_date < Month.parse(run.month).first:
            problems["deposit_date"] = "Before the payroll month"
        if problems:
            raise DomainValidationError(
                "Some details need attention: " + "; ".join(problems.values()),
                details={"fields": problems},
            )
        expense = await self._ctx.expenses.get(self._org, run.tds_expense_id)
        if expense.payment_status != PaymentStatus.PAID:
            await ExpenseService(self._ctx).set_payment_status(
                expense.id,
                PaymentStatusInput(
                    payment_status=PaymentStatus.PAID,
                    version=expense.version,
                    account_id=data.account_id,
                    payment_date=data.deposit_date,
                    reference=f"Challan {data.bsr_code}/{data.challan_serial}",
                ),
            )
        async with self._ctx.lock(self._org):
            current = await self._ctx.payroll_runs.get(self._org, run_id)
            self._check_version(current, data.version)
            saved = await self._ctx.payroll_runs.update(
                current.model_copy(
                    update={
                        "challan_bsr_code": data.bsr_code,
                        "challan_serial": data.challan_serial,
                        "challan_date": data.deposit_date,
                        "challan_amount": data.amount,
                        "challan_recorded_at": utc_now(),
                    }
                ),
                expected_version=data.version,
            )
        return await self._view(saved)

    # --- Opening figures --------------------------------------------------------------

    async def set_opening(self, employee_id: uuid.UUID, data: OpeningInput) -> Employee:
        """Salary and TDS earlier in a tax year (another employer, or months
        before Datadensity office). Used by drafts from now on; approved runs keep
        what they held."""
        self._require_manager()
        async with self._ctx.lock(self._org):
            e = await self._ctx.employees.get(self._org, employee_id)
            if e.version != data.version:
                raise ConflictError(
                    "Someone changed this employee since you opened it. Reload and try again.",
                    details={"current_version": e.version},
                )
            blank = data.gross == 0 and data.tds == 0
            return await self._ctx.employees.update(
                e.model_copy(
                    update={
                        "opening_tax_year": None if blank else data.tax_year,
                        "opening_gross": None if blank else data.gross,
                        "opening_tds": None if blank else data.tds,
                    }
                ),
                expected_version=data.version,
            )

    # --- Internals --------------------------------------------------------------------

    def _table(self, m: Month) -> TaxTable:
        try:
            return table_for(m.tax_year)
        except NoTaxTable as exc:
            raise DomainValidationError(str(exc)) from None

    async def _draft(self, run_id: uuid.UUID) -> PayrollRun:
        run = await self._ctx.payroll_runs.get(self._org, run_id)
        if run.status != PayrollStatus.DRAFT:
            raise DomainValidationError("This payroll is approved and can't be changed.")
        return run

    async def _slips(self, run_id: uuid.UUID) -> builtins.list[Payslip]:
        slips = [s for s in await self._ctx.payslips.list(self._org) if s.run_id == run_id]
        return sorted(slips, key=lambda s: s.employee_code)

    async def _so_far(
        self, m: Month, run_id: uuid.UUID, employees: builtins.list[Employee]
    ) -> dict[uuid.UUID, YearSoFar]:
        """Salary and TDS of the tax year before `m`, per employee: approved
        runs plus the opening figures."""
        earlier = {
            r.id
            for r in await self._ctx.payroll_runs.list(self._org)
            if r.tax_year == m.tax_year
            and r.month < str(m)
            and r.id != run_id
            and r.status != PayrollStatus.DRAFT
        }
        found: dict[uuid.UUID, YearSoFar] = {}
        for e in employees:
            opening = e.opening_tax_year == m.tax_year
            found[e.id] = YearSoFar(
                gross=(e.opening_gross or ZERO) if opening else ZERO,
                tds=(e.opening_tds or ZERO) if opening else ZERO,
            )
        if earlier:
            for s in await self._ctx.payslips.list(self._org):
                if s.run_id in earlier and s.employee_id in found:
                    f = found[s.employee_id]
                    found[s.employee_id] = YearSoFar(f.gross + s.gross, f.tds + s.tds)
        return found

    async def _work_out_all(
        self, run: PayrollRun, m: Month, table: TaxTable, kept: dict[uuid.UUID, Inputs]
    ) -> tuple[builtins.list[Payslip], builtins.list[Skipped]]:
        employees = await self._ctx.employees.list(self._org)
        paid, skipped = [], []
        for e in employees:
            reason = why_not_in(e, m)
            if reason is None:
                paid.append(e)
            elif e.status != EmployeeStatus.INVITED or e.joining_date is not None:
                skipped.append(Skipped(e.id, e.employee_code, e.name, reason))
        so_far = await self._so_far(m, run.id, paid)
        slips = []
        for e in paid:
            inputs = kept.get(e.id, Inputs())
            try:
                slips.append(work_out(e, m, run.id, table, self._profile, so_far[e.id], inputs))
            except DomainValidationError:
                # Kept unpaid leave no longer fits (the joining date moved): start afresh.
                slips.append(work_out(e, m, run.id, table, self._profile, so_far[e.id], Inputs()))
        slips.sort(key=lambda s: s.employee_code)
        return slips, skipped

    async def _view(self, run: PayrollRun) -> RunView:
        slips = await self._slips(run.id)
        skipped: builtins.list[Skipped] = []
        if run.status == PayrollStatus.DRAFT:
            m = Month.parse(run.month)
            included = {s.employee_id for s in slips}
            for e in await self._ctx.employees.list(self._org):
                if e.id in included:
                    continue
                reason = why_not_in(e, m)
                if reason is None:
                    reason = "Not in the draft yet: press Recalculate"
                if e.status == EmployeeStatus.INVITED and e.joining_date is None:
                    continue
                if reason in ("Joins after this month", "Left before this month"):
                    continue
                skipped.append(Skipped(e.id, e.employee_code, e.name, reason))
        salary_paid = await self._is_paid(run.salary_expense_id)
        tds_paid = run.total_tds <= 0 or await self._is_paid(run.tds_expense_id)
        return RunView(run, slips, skipped, salary_paid, tds_paid)

    async def _is_paid(self, expense_id: uuid.UUID | None) -> bool:
        if not expense_id:
            return False
        try:
            e = await self._ctx.expenses.get(self._org, expense_id)
        except NotFoundError:
            return False
        return e.payment_status == PaymentStatus.PAID

    async def _book(
        self,
        run: PayrollRun,
        kind: str,
        description: str,
        slips: builtins.list[Payslip],
        amount,
        *,
        payee: str,
    ) -> Expense | None:
        """An approved expense for the run, made once."""
        if not slips:
            return None
        m = Month.parse(run.month)
        view = await ExpenseService(self._ctx).create(
            ExpenseInput(
                expense_date=m.last,
                category=SALARY_CATEGORY,
                description=description,
                reference=f"Payroll {m}",
                currency=run.currency,
                lines=[
                    LineIn(
                        description=f"{s.employee_code} {s.employee_name}"[:500],
                        unit_price=amount(s),
                    )
                    for s in slips
                ],
            ),
            allow_duplicate=True,
            idempotency_key=f"payroll:{run.id}:{kind}",
        )
        expense = view.expense
        if expense.status == ExpenseStatus.APPROVED:
            return expense
        async with self._ctx.lock(self._org):
            current = await self._ctx.expenses.get(self._org, expense.id)
            return await self._ctx.expenses.update(
                current.model_copy(
                    update={
                        "status": ExpenseStatus.APPROVED,
                        "source": "payroll",
                        "vendor_name": payee,
                    }
                ),
                expected_version=current.version,
            )

    @staticmethod
    def _check_version(run: PayrollRun, version: int) -> None:
        if run.version != version:
            raise ConflictError(
                "This payroll changed since you opened it. Reload and try again.",
                details={"current_version": run.version},
            )

    def _require_manager(self) -> None:
        if not self._ctx.is_manager:
            raise PermissionDeniedError("Only owners and admins can see and run payroll.")


async def employee_payslips(ctx: FinanceContext, employee_id: uuid.UUID) -> list[Payslip]:
    """An employee's payslips of paid runs, newest first (the portal, D-051)."""
    paid = {
        r.id
        for r in await ctx.payroll_runs.list(ctx.organization_id)
        if r.status == PayrollStatus.PAID
    }
    slips = [
        s
        for s in await ctx.payslips.list(ctx.organization_id)
        if s.employee_id == employee_id and s.run_id in paid
    ]
    return sorted(slips, key=lambda s: s.month, reverse=True)


def due_soon(run: PayrollRun, today: date) -> bool:
    """TDS held but not yet deposited, with the due date today or past."""
    return run.total_tds > 0 and run.challan_recorded_at is None and run.tds_due_date <= today
