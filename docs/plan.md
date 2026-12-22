# LedgerPilot — Product Development & Implementation Plan

> **An AI-powered finance operations copilot for startup founders.**

## 1. Project Overview

### 1.1 Product Vision

LedgerPilot is an AI-powered financial operations assistant designed to help startup founders manage routine financial operations without requiring a dedicated finance team.

It acts as an intelligent layer between a business's communication channels, documents, and accounting software.

Founders should be able to share invoices, bills, receipts, and financial instructions through familiar platforms such as Gmail, Slack, and WhatsApp. LedgerPilot processes the information, understands the financial intent, prepares the required operation, and requests human approval before executing it.

### 1.2 Target Customers

- Startup founders and co-founders.
- Small businesses without dedicated finance teams.
- Early-stage startups managing invoices and expenses manually.
- Businesses looking to automate repetitive finance operations.

### 1.3 Core Product Philosophy

LedgerPilot is a **finance operations copilot, not an autonomous accountant**.

The system should:

1. Understand financial information received through different channels.
2. Extract structured data from messages and documents.
3. Identify the financial operation required.
4. Validate the extracted information.
5. Prepare a proposed financial transaction.
6. Request approval from an authorized user.
7. Execute the approved operation.
8. Maintain a complete audit trail.

No financial operation should be executed solely on an unvalidated AI response.

---

# 2. Technology Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js, React, TypeScript |
| Styling | Tailwind CSS |
| Backend | Python, FastAPI |
| Authentication | Google OAuth 2.0 |
| Business data storage | Google Sheets API |
| Document storage | Google Drive API |
| AI processing | LLM API with structured outputs |
| OCR / PDF processing | Document extraction libraries and OCR |
| Background processing | Celery |
| Job queue / cache | Redis |
| Deployment | Docker |
| Version control | Git and GitHub |

### Important architectural decision

Google Sheets will act as the primary business-record store during the MVP and initial pilot.

Each organization will receive its own dedicated Google Spreadsheet in its Google Drive.

Google Sheets will store structured business records, while Google Drive will store the actual documents, such as PDFs, images, and receipts.

OAuth tokens and secrets will never be stored in Google Sheets. They must be stored securely on the backend using encrypted secret storage.

---

# 3. System Architecture

The application will consist of the following major components:

```text
                    USER
                      |
          +-----------+-----------+
          |                       |
      Frontend                Integrations
      Next.js              Gmail / Slack /
          |                WhatsApp
          |                       |
          +-----------+-----------+
                      |
                 FastAPI Backend
                      |
       +--------------+--------------+
       |              |              |
   Auth Service   Finance Services   AI Engine
       |              |              |
       |          Invoice Service    |
       |          Expense Service    |
       |          Approval Service   |
       |              |              |
       +--------------+--------------+
                      |
              Storage Abstraction
                      |
          +-----------+-----------+
          |                       |
     Google Sheets           Google Drive
     Business Records        Documents
          |
     Background Workers
          |
     Accounting Integrations
     (QuickBooks / Xero / Tally)
```

### Architecture principles

- Frontend must never communicate directly with Google Sheets.
- All business operations must go through the backend.
- AI should propose operations, not directly execute accounting changes.
- Financial calculations and validations must be deterministic.
- Every business record must have a UUID.
- Every important operation must generate an audit event.
- Background processing must support retries and duplicate prevention.
- Storage access must be isolated behind a repository abstraction.

---

# 4. Development Phases

## Phase 1 — Project Foundation and Infrastructure

### Objective

Establish the development environment, application structure, backend foundation, frontend foundation, and configuration management.

### Tasks

**Repository and project setup**

- Create the GitHub repository.
- Initialize the Next.js frontend.
- Initialize the FastAPI backend.
- Configure Docker and Docker Compose.
- Establish environment-variable management.
- Configure development and production environments.
- Establish logging and error-handling conventions.

**Backend foundation**

- Configure FastAPI.
- Create the application entry point.
- Configure API routing.
- Add request validation using Pydantic.
- Implement centralized exception handling.
- Add health-check endpoints.
- Configure CORS.
- Establish service and repository layers.

**Frontend foundation**

- Initialize Next.js with TypeScript.
- Configure Tailwind CSS.
- Create the application layout.
- Build the navigation structure.
- Create authentication pages.
- Establish reusable UI components.

### Deliverables

- Running frontend.
- Running backend.
- Docker-based development environment.
- Initial API structure.
- GitHub repository with a clean project structure.

---

## Phase 2 — Google Authentication and Organization Management

### Objective

Allow founders to authenticate using Google and create an organization within LedgerPilot.

### Google Cloud configuration

- Create a Google Cloud project.
- Enable Google Sheets API.
- Enable Google Drive API.
- Configure Google Auth Platform.
- Configure OAuth consent screen.
- Create OAuth web client credentials.
- Configure authorized redirect URIs.
- Configure test users during development.

### Authentication implementation

Implement Google Sign-In using OAuth 2.0.

The authentication process should:

1. Redirect the user to Google.
2. Authenticate the user.
3. Retrieve the user's basic profile information.
4. Verify the identity on the backend.
5. Create or retrieve the corresponding LedgerPilot user.
6. Establish an authenticated application session.

Use the following scopes for basic identity:

- `openid`
- `email`
- `profile`

### Google Sheets authorization

Google Sign-In and Google Sheets authorization are separate permissions.

After authentication, request the additional Google Drive permission needed to create and manage the application's spreadsheet.

For the MVP, prefer the `drive.file` scope.

Request offline access so the backend can securely retain a refresh token and access Google APIs when the user is not actively logged in.

### Organization management

Implement:

- Organization creation.
- Organization profile.
- Organization ownership.
- User membership.
- Organization-level configuration.
- User-to-organization relationships.

### Deliverables

- Google authentication.
- User management.
- Organization creation.
- Secure OAuth token management.
- Google Sheets authorization.

---

## Phase 3 — Google Sheets Storage Engine

### Objective

Build the complete Google Sheets integration and establish it as the primary business-record storage layer.

This is one of the most important phases because all subsequent finance modules will depend on it.

### 3.1 Spreadsheet provisioning

When an organization connects Google Sheets:

1. Create a dedicated spreadsheet in the organization's Google Drive.
2. Name it `LedgerPilot Finance DB`.
3. Create all required worksheets.
4. Insert the predefined column headers.
5. Apply basic formatting.
6. Protect application-managed ranges where appropriate.
7. Save the spreadsheet ID against the organization.
8. Store the spreadsheet URL for application access.

### 3.2 Spreadsheet schema

The spreadsheet should contain the following tabs:

| Worksheet | Purpose |
|---|---|
| Organizations | Organization information |
| Users | Registered users |
| Customers | Customer records |
| Vendors | Vendor records |
| Invoices | Invoice headers |
| InvoiceItems | Invoice line items |
| Expenses | Expense records |
| ExpenseItems | Expense line items |
| Documents | Uploaded documents |
| Messages | Incoming communication records |
| Approvals | Approval requests and decisions |
| AccountingSync | Accounting synchronization records |
| AuditLog | Immutable operation history |
| Jobs | Background processing status |

### 3.3 Record structure

Every business record should contain common fields wherever applicable:

- `id` — UUID.
- `organization_id` — Organization identifier.
- `created_at` — Creation timestamp.
- `updated_at` — Last update timestamp.
- `status` — Current record status.
- `source` — Origin of the record.
- `external_id` — Identifier from an external platform, if applicable.

Never use Google Sheets row numbers as permanent record identifiers.

### 3.4 Storage abstraction

Create a dedicated storage layer.

Suggested files:

```text
storage/
    sheets_client.py
    sheets_provisioner.py
    sheets_repository.py
    schema.py
```

The rest of the application should never need to know how Google Sheets works internally.

Expose repository operations such as:

```python
create_invoice()
get_invoice()
update_invoice()
list_invoices()

create_expense()
get_expense()
update_expense()
list_expenses()

create_customer()
create_vendor()

create_approval()
get_approval()
```

### 3.5 API operations

Implement:

- Reading individual records.
- Reading multiple records.
- Appending records.
- Updating records.
- Batch reading.
- Batch writing.
- Spreadsheet provisioning.
- Worksheet validation.
- Error handling.
- Retry mechanisms.

Use Google Sheets API operations such as:

- `values.get`
- `values.append`
- `values.batchGet`
- `values.update`
- `values.batchUpdate`

### 3.6 Data integrity

Google Sheets does not provide traditional database guarantees.

Therefore, implement:

- UUID-based identification.
- Duplicate-write prevention.
- Idempotency keys.
- Serialized writes per organization.
- Version checks before updates.
- Retry handling with exponential backoff.
- Manual-edit detection.
- Audit logging.
- Periodic integrity checks.

Use a background job queue for operations that may take time.

### Deliverables

- Automatic spreadsheet creation.
- Complete worksheet structure.
- Reusable Google Sheets repository.
- CRUD operations.
- Secure token handling.
- Data validation and error recovery.
- Successful end-to-end storage tests.

---

## Phase 4 — Core Finance Data Models and Services

### Objective

Build the business logic independently of AI and communication integrations.

At this stage, LedgerPilot should already be able to manage financial records through its own API and dashboard.

### 4.1 Customer management

Implement:

- Create customer.
- Update customer.
- Delete or archive customer.
- List customers.
- Search customers.
- Customer details.
- Customer transaction history.

Customer fields may include:

- Name.
- Email.
- Phone.
- Billing address.
- Tax identification details.
- Currency.
- Payment terms.

### 4.2 Vendor management

Implement:

- Create vendor.
- Update vendor.
- Archive vendor.
- Search vendors.
- Vendor details.
- Vendor expense history.

### 4.3 Invoice management

Implement:

- Invoice creation.
- Invoice editing.
- Invoice listing.
- Invoice details.
- Invoice item management.
- Invoice status tracking.
- Customer association.
- Due-date management.
- Currency management.
- Tax calculations.

Suggested invoice statuses:

```text
DRAFT
PENDING_APPROVAL
APPROVED
SENT
PARTIALLY_PAID
PAID
OVERDUE
CANCELLED
```

### 4.4 Expense management

Implement:

- Expense creation.
- Expense editing.
- Expense categorization.
- Vendor association.
- Receipt association.
- Expense listing.
- Expense details.
- Expense status tracking.

Suggested expense fields:

- Vendor.
- Amount.
- Currency.
- Tax.
- Expense date.
- Category.
- Description.
- Receipt reference.
- Payment status.

### 4.5 Financial validation

All financial calculations must be handled by deterministic backend code.

Implement:

- Subtotal calculation.
- Tax calculation.
- Total calculation.
- Currency validation.
- Required-field validation.
- Duplicate invoice detection.
- Duplicate expense detection.
- Vendor and customer matching.

Use decimal arithmetic rather than floating-point arithmetic for financial values.

### Deliverables

- Customer service.
- Vendor service.
- Invoice service.
- Expense service.
- Finance APIs.
- Complete CRUD functionality.
- Financial validation layer.

---

## Phase 5 — Document Management and Intelligence

### Objective

Allow users to upload financial documents and automatically extract useful information from them.

### 5.1 Document upload

Support:

- PDF documents.
- JPEG images.
- PNG images.
- Scanned receipts.
- Invoice documents.
- Bills.
- Expense receipts.

### 5.2 Google Drive storage

Uploaded documents should be stored in a dedicated Google Drive folder associated with the organization.

The Documents worksheet should contain:

- Document UUID.
- Organization ID.
- File name.
- MIME type.
- Google Drive file ID.
- Document category.
- Upload timestamp.
- Processing status.
- Associated financial record ID.

Never store large PDF or image files directly inside spreadsheet cells.

### 5.3 Document processing pipeline

Implement the following pipeline:

```text
Document Upload
      |
      v
File Validation
      |
      v
Google Drive Storage
      |
      v
Text Extraction / OCR
      |
      v
AI Classification
      |
      v
Structured Data Extraction
      |
      v
Backend Validation
      |
      v
Financial Record Proposal
```

### 5.4 AI document classification

The AI should classify documents into categories such as:

- Sales invoice.
- Purchase invoice.
- Expense receipt.
- Payment confirmation.
- Credit note.
- Other financial document.

### 5.5 Structured information extraction

Extract relevant fields such as:

- Invoice number.
- Vendor name.
- Customer name.
- Invoice date.
- Due date.
- Subtotal.
- Tax amount.
- Total amount.
- Currency.
- Line items.
- Payment information.

The extraction result should follow a predefined JSON schema.

### 5.6 Validation

The backend must validate:

- Required fields.
- Numeric values.
- Subtotal and total consistency.
- Tax calculations.
- Vendor identity.
- Customer identity.
- Duplicate document detection.
- Existing invoice references.

If the AI is uncertain, the system should mark the relevant field for manual review.

### Deliverables

- Document upload API.
- Google Drive integration.
- OCR pipeline.
- AI document classifier.
- Structured data extractor.
- Validation engine.
- Document-to-financial-record association.

---

## Phase 6 — AI Finance Copilot

### Objective

Allow LedgerPilot to understand financial instructions received through natural language.

This phase turns the application from a conventional finance management dashboard into an intelligent finance operations copilot.

### 6.1 Intent classification

The AI should identify what the user wants to do.

Examples:

- Create an invoice.
- Record an expense.
- Register a new vendor.
- Find an existing invoice.
- Check an outstanding payment.
- Update invoice details.
- Ask a financial question.

### 6.2 Entity extraction

Extract relevant entities:

- Customer.
- Vendor.
- Amount.
- Currency.
- Invoice number.
- Date.
- Due date.
- Tax.
- Description.
- Payment terms.

### 6.3 Natural-language understanding

Example instruction:

> Create an invoice for ABC Technologies for ₹25,000 for software development services, due in 15 days.

The AI should convert this into a structured proposal.

Example:

```json
{
  "intent": "CREATE_INVOICE",
  "customer_name": "ABC Technologies",
  "amount": 25000,
  "currency": "INR",
  "description": "Software development services",
  "due_date_offset_days": 15
}
```

The backend should resolve the customer, calculate the invoice, validate all fields, and prepare the record.

### 6.4 AI and backend separation

The AI must not directly write financial records into Google Sheets.

Instead:

```text
User Instruction
      |
      v
AI Intent Detection
      |
      v
Structured JSON
      |
      v
Backend Validation
      |
      v
Finance Service
      |
      v
Proposed Transaction
      |
      v
Human Approval
```

### 6.5 Financial assistant queries

Support questions such as:

- How much do we owe our vendors?
- Which invoices are overdue?
- What were our expenses this month?
- How much revenue was invoiced?
- Which customers have outstanding invoices?

The AI should retrieve information through controlled backend functions and use actual records as the basis for its response.

### Deliverables

- Intent classifier.
- Entity extraction.
- Structured AI outputs.
- Natural-language command processing.
- Financial question-answering.
- Backend validation integration.

---

## Phase 7 — Approval and Workflow Engine

### Objective

Implement a reliable human-in-the-loop system before any financial operation is executed.

### 7.1 Workflow lifecycle

Use the following workflow:

```text
RECEIVED
   |
   v
PROCESSING
   |
   v
PROPOSED
   |
   v
PENDING_APPROVAL
   |
   +-----------> REJECTED
   |
   v
APPROVED
   |
   v
EXECUTING
   |
   +-----------> EXECUTION_FAILED
   |
   v
COMPLETED
```

### 7.2 Approval interface

The dashboard should display:

- Proposed operation.
- Transaction details.
- Source document or message.
- Extracted information.
- Validation results.
- Missing information.
- Confidence indicators.
- Approve action.
- Reject action.
- Edit action.

### 7.3 Approval rules

Implement:

- Organization-level approval permissions.
- Authorized user checks.
- Approval history.
- Rejection reasons.
- Approval timestamps.
- Transaction version checks.

An approval must apply to the exact transaction version that was reviewed.

If the transaction changes after approval, the previous approval must become invalid.

### 7.4 Execution safety

Implement:

- Idempotency keys.
- Duplicate execution prevention.
- Execution locks.
- Retry handling.
- Failure states.
- Audit events.

Payment execution should remain outside the initial MVP.

### Deliverables

- Approval service.
- Approval dashboard.
- Role-based approval permissions.
- Workflow state machine.
- Safe execution mechanism.
- Complete approval audit trail.

---

## Phase 8 — Communication Channel Integrations

### Objective

Allow users to interact with LedgerPilot through the platforms they already use.

Build each integration independently using a common message-processing interface.

### 8.1 Gmail integration

Implement:

- Google Gmail authorization.
- Email retrieval.
- Email metadata extraction.
- Attachment retrieval.
- Email classification.
- Sender identification.
- Thread association.
- Email processing status.

The system should be able to identify incoming invoices, bills, receipts, and finance-related instructions.

### 8.2 Slack integration

Implement:

- Slack OAuth.
- Workspace connection.
- Bot installation.
- Message event handling.
- File attachment retrieval.
- User identification.
- Approval notifications.
- Interactive approval actions.

### 8.3 WhatsApp integration

Use the official WhatsApp Business Platform.

Implement:

- Business account connection.
- Webhook verification.
- Incoming message handling.
- Media retrieval.
- Document processing.
- Sender identification.
- Approval notifications.
- Status updates.

Ordinary personal WhatsApp automation should not be used as the production integration.

### 8.4 Unified message processing

All incoming messages should be converted into a common internal structure.

Example:

```json
{
  "message_id": "uuid",
  "organization_id": "uuid",
  "source": "GMAIL",
  "sender": "finance@example.com",
  "content": "Please record this invoice",
  "attachments": [],
  "received_at": "timestamp",
  "processing_status": "RECEIVED"
}
```

The same processing pipeline should work regardless of whether a message originates from Gmail, Slack, or WhatsApp.

### Deliverables

- Gmail integration.
- Slack integration.
- WhatsApp Business integration.
- Unified message model.
- Attachment ingestion.
- Message processing pipeline.
- Cross-channel approval notifications.

---

## Phase 9 — Dashboard and User Experience

### Objective

Build the central interface through which founders monitor and control their financial operations.

### Main dashboard sections

**1. Overview**

- Total invoiced revenue.
- Outstanding invoices.
- Total expenses.
- Pending approvals.
- Recent financial activity.

**2. Financial Inbox**

- Incoming emails.
- Uploaded documents.
- Financial instructions.
- Processing status.
- Proposed operations.

**3. Invoices**

- Invoice list.
- Invoice creation.
- Invoice details.
- Customer information.
- Invoice status.
- Due dates.

**4. Expenses**

- Expense list.
- Expense creation.
- Vendor information.
- Receipt previews.
- Expense categories.

**5. Approvals**

- Pending approvals.
- Approved transactions.
- Rejected transactions.
- Approval history.

**6. Customers and Vendors**

- Customer directory.
- Vendor directory.
- Contact information.
- Associated transactions.

**7. Integrations**

- Google account.
- Google Sheets connection.
- Gmail connection.
- Slack connection.
- WhatsApp connection.
- Accounting software connections.

**8. Settings**

- Organization details.
- Team members.
- Permissions.
- Approval configuration.
- Currency preferences.

### Deliverables

- Complete dashboard.
- Finance inbox.
- Invoice interface.
- Expense interface.
- Approval interface.
- Integration management.
- Organization settings.

---

## Phase 10 — Accounting Software Integration

### Objective

Connect LedgerPilot with established accounting software instead of attempting to replace it.

The accounting software should remain the authoritative bookkeeping system wherever the customer uses one.

### Initial provider strategy

Start with one global accounting provider:

- QuickBooks Online, or
- Xero.

Choose one for the first production integration rather than attempting to support every provider simultaneously.

Add TallyPrime through a separate adapter later.

### Integration architecture

Use an adapter pattern:

```text
                 LedgerPilot
                      |
             Accounting Service
                      |
          +-----------+-----------+
          |           |           |
       QuickBooks    Xero       Tally
        Adapter     Adapter    Adapter
```

### Features

- Accounting authorization.
- Customer synchronization.
- Vendor synchronization.
- Invoice synchronization.
- Expense synchronization.
- External ID mapping.
- Sync status tracking.
- Error handling.
- Retry mechanisms.

### TallyPrime consideration

TallyPrime may require a local connector agent on the customer's machine to communicate with the locally running Tally installation.

The connector should communicate securely with LedgerPilot rather than exposing the local Tally interface publicly.

### Deliverables

- Accounting adapter interface.
- First accounting provider integration.
- Record synchronization.
- External ID mapping.
- Sync logs.
- Failure recovery.

---

## Phase 11 — Testing, Security and Reliability

### Objective

Make LedgerPilot reliable enough for real businesses to use with financial information.

### Functional testing

Test:

- Google authentication.
- Organization creation.
- Spreadsheet provisioning.
- CRUD operations.
- Document upload.
- OCR.
- AI extraction.
- Financial validation.
- Approval workflows.
- Message processing.
- Accounting synchronization.

### Concurrency testing

Test:

- Simultaneous invoice creation.
- Duplicate message delivery.
- Duplicate document uploads.
- Multiple approval attempts.
- Concurrent spreadsheet updates.
- Worker retries.

### Security

Implement:

- Secure session management.
- Encrypted OAuth refresh tokens.
- Organization-level data isolation.
- Role-based permissions.
- API authentication.
- Input validation.
- Webhook signature verification.
- Secure file handling.
- Audit logging.
- Secret management.

### Reliability

Implement:

- Structured application logs.
- Background job monitoring.
- Failed-job recovery.
- Exponential backoff.
- Idempotent operations.
- Health checks.
- Backup and recovery procedures.
- Spreadsheet integrity checks.

### Important Google Sheets limitation

Google Sheets is suitable for the MVP and controlled early pilots, but it is not a full transactional database.

It does not provide SQL-style unique constraints, indexed queries, relational joins, or multi-record transaction guarantees.

The architecture should therefore keep the storage layer replaceable. As usage grows, PostgreSQL can replace Google Sheets for business records without rewriting the finance services.

### Deliverables

- Test suite.
- Security review.
- Reliability checks.
- Error monitoring.
- Recovery procedures.
- Production-readiness checklist.

---

## Phase 12 — Deployment and Initial Launch

### Objective

Deploy LedgerPilot and onboard the first real customers.

### Deployment

- Containerize frontend and backend.
- Configure production environment variables.
- Deploy backend APIs.
- Deploy frontend.
- Configure HTTPS.
- Configure domain and DNS.
- Configure Google OAuth production redirect URIs.
- Configure background workers.
- Configure Redis.
- Configure application logging and monitoring.

### Initial pilot

Start with a small group of startup founders.

Focus on validating:

- Document ingestion.
- Invoice extraction.
- Expense extraction.
- Approval experience.
- Google Sheets reliability.
- Financial data accuracy.
- Communication integrations.

### Launch criteria

Before onboarding real customers:

- Google authentication works.
- Each organization gets its own spreadsheet.
- Business records can be created and retrieved.
- Financial calculations are validated.
- Documents are securely stored.
- AI-generated proposals require approval.
- Duplicate operations are prevented.
- Audit logs are available.
- Failed jobs can be recovered.

### Deliverables

- Production deployment.
- Working onboarding flow.
- Initial pilot customers.
- User feedback.
- MVP release.

---

# 5. Recommended MVP Scope

The full product vision is broad. The first release should focus on proving that LedgerPilot can reliably convert incoming financial information into approved financial records.

### Must-have MVP features

- Google authentication.
- Organization creation.
- Google Sheets authorization.
- Automatic spreadsheet provisioning.
- Customer management.
- Vendor management.
- Invoice management.
- Expense management.
- Document upload.
- Google Drive storage.
- OCR and AI extraction.
- Financial validation.
- Approval workflow.
- Basic dashboard.
- Audit logging.

### Integrations to prioritize

1. Google Sheets and Drive.
2. Gmail.
3. One accounting provider.

Slack and WhatsApp should follow once the core processing pipeline is stable.

### Features to postpone

- Automatic payment execution.
- Advanced bank reconciliation.
- Payroll management.
- Tax filing.
- Complex financial forecasting.
- Multiple accounting providers.
- Advanced recurring billing.
- Autonomous financial decision-making.

---

# 6. Suggested Backend Project Structure

```text
ledgerpilot/
│
├── frontend/
│   └── src/
│       ├── app/
│       ├── components/
│       ├── dashboard/
│       ├── invoices/
│       ├── expenses/
│       ├── approvals/
│       └── integrations/
│
├── backend/
│   └── app/
│       │
│       ├── api/
│       │   ├── auth.py
│       │   ├── organizations.py
│       │   ├── customers.py
│       │   ├── vendors.py
│       │   ├── invoices.py
│       │   ├── expenses.py
│       │   ├── documents.py
│       │   └── approvals.py
│       │
│       ├── integrations/
│       │   ├── google_auth.py
│       │   ├── google_drive.py
│       │   ├── gmail.py
│       │   ├── slack.py
│       │   ├── whatsapp.py
│       │   └── accounting/
│       │       ├── base.py
│       │       ├── quickbooks.py
│       │       ├── xero.py
│       │       └── tally.py
│       │
│       ├── storage/
│       │   ├── sheets_client.py
│       │   ├── sheets_provisioner.py
│       │   ├── sheets_repository.py
│       │   └── schema.py
│       │
│       ├── ai/
│       │   ├── classifier.py
│       │   ├── extractor.py
│       │   └── validator.py
│       │
│       ├── services/
│       │   ├── invoice_service.py
│       │   ├── expense_service.py
│       │   ├── customer_service.py
│       │   ├── vendor_service.py
│       │   ├── approval_service.py
│       │   ├── document_service.py
│       │   └── workflow_service.py
│       │
│       ├── workers/
│       │   ├── message_worker.py
│       │   ├── document_worker.py
│       │   └── accounting_worker.py
│       │
│       ├── core/
│       │   ├── config.py
│       │   ├── security.py
│       │   └── logging.py
│       │
│       └── main.py
│
├── docs/
│   ├── architecture.md
│   ├── database-schema.md
│   └── api-specification.md
│
├── docker-compose.yml
├── .env.example
├── .gitignore
└── README.md
```

---

# 7. Development Order and Dependencies

The recommended implementation sequence is:

```text
Project Foundation
        |
        v
Google Authentication
        |
        v
Google Sheets Storage Engine
        |
        v
Finance Data Models and Services
        |
        v
Document Management and OCR
        |
        v
AI Finance Copilot
        |
        v
Approval and Workflow Engine
        |
        v
Dashboard Integration
        |
        v
Gmail Integration
        |
        v
Accounting Integration
        |
        v
Slack and WhatsApp
        |
        v
Testing and Security
        |
        v
Deployment and Pilot Launch
```

Some frontend and backend work can happen in parallel, but the dependencies should be respected. For example, the invoice interface can be designed while the invoice service is being developed, but it should not be considered complete until it is connected to the real backend.

---

# 8. First Technical Milestone: Google Sheets POC

Before implementing the AI engine or communication integrations, build a small independent proof of concept.

### Expected functionality

1. User signs in with Google.
2. User authorizes Google Sheets access.
3. Backend automatically creates a spreadsheet.
4. Backend creates an `Invoices` worksheet.
5. FastAPI exposes an invoice creation endpoint.
6. User submits invoice details through React.
7. Backend validates the invoice.
8. Backend inserts the invoice into Google Sheets.
9. Backend retrieves the invoice.
10. React dashboard displays the saved invoice.

### Success criteria

The proof of concept is successful when an invoice can be created through the frontend, stored in the user's own Google Spreadsheet, retrieved through the backend, and displayed again after refreshing the page.

Only after this works reliably should the project move to document processing and AI extraction.

---

# 9. Final Product Goal

The eventual LedgerPilot experience should look like this:

A founder receives an invoice over Gmail, forwards it to LedgerPilot, or uploads it through the dashboard.

LedgerPilot automatically:

1. Reads the message.
2. Retrieves the attachment.
3. Extracts the invoice information.
4. Identifies the vendor.
5. Checks for duplicates.
6. Validates the amounts and tax.
7. Creates a proposed expense.
8. Requests approval.
9. Records the approved transaction.
10. Synchronizes it with connected accounting software.
11. Updates the organization's financial records.

The founder remains in control while LedgerPilot handles the repetitive operational work.

**The central objective is simple: reduce the amount of manual finance administration required to run a startup, without compromising financial accuracy, security, or control.**