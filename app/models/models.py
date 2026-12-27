"""
SQLAlchemy Database Models (models.py)

Defines ORM database schemas for:

1. HRContacts:
   Legacy HR contact records table (`hr_contacts`).

2. HRContactsV2:
   Fresh HR contact records table (`hr_contacts_v2`).

3. HRContactEmail:
   Stores multiple email addresses for a single HR contact.

4. HRContactPhone:
   Stores multiple phone numbers for a single HR contact.

5. EmailTransaction:
   Transaction tracking table for email delivery state.

6. User:
   Registered application user (signup/login), email + mobile.

7. OTP:
   One-time-password records used to verify a user's email
   during signup (and, later, password reset).
"""

from sqlalchemy import (
    Column,
    Integer,
    String,
    DateTime,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    CheckConstraint,
)
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database.database import Base

class User(Base):
    """
    Registered Application User.

    Created in a "pending" state at signup (`is_email_verified=False`,
    `is_active=False`, `password_hash=None`). Only becomes usable for
    login once the signup flow completes end-to-end:

        1. POST /auth/signup        -> row created here, OTP emailed.
        2. POST /auth/verify-otp    -> `is_email_verified` set True.
        3. POST /auth/set-password  -> `password_hash` set,
                                        `is_active` set True.

    `mobile` is collected but never OTP-verified (email-only
    verification, by design) -- do not treat it as a trusted contact
    method.
    """

    __tablename__ = "users"

    id = Column(
        Integer,
        primary_key=True,
        index=True 
        )

    name = Column(String,
                  nullable=False,
                  )

    mobile = Column(String,
                    nullable= True)

    email = Column(String,
          unique=True,
                nullable=False,
                index=True
                )
    password_hash = Column(
        String,
        nullable=True,
        )
    is_email_verified = Column(
      Boolean, nullable=False, default=False  
    )

    is_active = Column(
        Boolean, nullable=False, default=False
    )
    role = Column(String, nullable=False,default="user")
    google_id = Column(String,unique=True, nullable=True)
    auth_provider = Column(String,nullable=False,default="local")
    created_at = Column(DateTime(timezone=True),server_default=func.now())
    # Set when an admin blocks the account (is_active only means signup finished)
    blocked_at = Column(DateTime(timezone=True), nullable=True)
    blocked_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # Tokens issued before this moment are refused (set by a password reset)
    sessions_valid_after = Column(DateTime(timezone=True), nullable=True)
    email_transactions = relationship("EmailTransaction",back_populates="user")

class OTP(Base):
    """
    One-Time-Password Records.

    One row per OTP sent to a user. `otp_hash` stores a hash of the
    code (same as a password), never the plain digits -- verification
    hashes the submitted code and compares, mirroring password login.

    `purpose` distinguishes what the OTP is for (e.g. "signup" today,
    "password_reset" later), so a user can have multiple OTP rows
    without them being usable interchangeably.

    `attempts` counts failed verification tries against this specific
    OTP, so repeated wrong guesses can be capped instead of allowing
    unlimited brute-force attempts against a 6-digit code.
    """

    __tablename__ = "otps"

    id = Column(Integer,primary_key=True, index=True)
    user_id = Column(Integer,ForeignKey("users.id",ondelete="CASCADE"),nullable=False,index=True)
    otp_hash = Column(String,nullable=False)
    purpose = Column(String,nullable=False)
    expires_at = Column(DateTime(timezone=True),nullable=False)
    is_used = Column(Boolean,nullable=False,default=False)
    attempts = Column(Integer,nullable=False,default=0)
    created_at = Column(DateTime(timezone=True),server_default=func.now())

class UserSMTPCredential(Base):
    """
        Per-User SMTP Credential.

        Stores each user's own SMTP sender email and encrypted app
        password, used to send cold emails from their own account.
        Encrypted (not hashed) because the raw password must be
        recoverable at send time to authenticate with the SMTP server.
    """
    __tablename__ = "user_smtp_credentials"
    id = Column(Integer,primary_key=True,index=True)
    user_id = Column(Integer,ForeignKey("users.id",ondelete="CASCADE"),unique=True,nullable=False,index=True)
    smtp_server = Column(String,nullable=False,default="smtp.gmail.com")
    smtp_port = Column(Integer,nullable=False,default=587)
    email_address = Column(String,nullable=False)
    encrypted_password = Column(String,nullable=False)
    is_active = Column(Boolean, nullable=False,default=True)
    created_at = Column(DateTime(timezone=True),server_default=func.now())


class UserEmailTemplate(Base):
    """
    Per-User Email Template.

    Stores each user's own cold email templates, replacing the
    previously hardcoded template file. `is_default` marks which
    template is used automatically when sending, if a user has
    more than one saved.
    """
    __tablename__ = "user_email_templates"

    id = Column(Integer, primary_key=True,index=True)
    user_id = Column(Integer, ForeignKey("users.id",ondelete="CASCADE"),nullable=False,index=True)
    name = Column(String,nullable=False)
    subject = Column(String,nullable=True)
    content = Column(String,nullable=False)
    is_default = Column(Boolean,nullable=False,default=False)
    created_at = Column(DateTime(timezone=True),server_default=func.now())
    
     

class UserResume(Base):
    """
    Per-User Resume.

    Stores multiple resume versions per user; only one version
    is marked active (`is_active=True`) at a time -- that is the
    one attached when sending cold emails.
    """
    __tablename__ = "user_resumes"

    id = Column(Integer,primary_key=True,index=True)
    user_id = Column(Integer,ForeignKey("users.id",ondelete="CASCADE"),nullable=False,index=True)
    file_path = Column(String,nullable=False)
    version_number = Column(Integer,nullable=False)
    is_active= Column(Boolean,nullable=False,default=True)
    uploaded_at = Column(DateTime(timezone=True),server_default=func.now())


class HRContacts(Base):
    """
    Legacy HR Contacts Table.

    Stores basic recruiter and company representative
    contact information.
    """

    __tablename__ = "hr_contacts"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    name = Column(
        String,
        nullable=False
    )

    email = Column(
        String,
        unique=True,
        nullable=False,
        index=True
    )

    title = Column(
        String,
        nullable=True
    )

    company = Column(
        String,
        nullable=True
    )

    phone = Column(
        String,
        nullable=True
    )


class Company(Base):
    """
    One row per real company, so "TCS", "tcs " and "TCS Pvt Ltd" are the
    same company. Contacts (and later jobs) point here by company_id.

    name:       how it is shown, the first spelling we saw
    name_key:   the cleaned name used for matching (app/core/company_names.py),
                unique, so the same company can't be saved twice
    """

    __tablename__ = "companies"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    name_key = Column(String(150), nullable=False, unique=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Job(Base):
    """
    A job opening at a company, added by any user and shown to everyone
    once an admin approves it.

    status:      pending -> approved -> closed, or pending -> rejected
    expires_at:  approved_at + 30 days; after it the job counts as closed
                 (the list query checks the time, no nightly job needed)
    embedding:   the JD as 1024 numbers, made by Voyage on the server (NULL until then);
                 used to find similar jobs (pgvector)
    """

    __tablename__ = "jobs"
    __table_args__ = (
        # HNSW index for "jobs like this one": cosine distance, the <=> operator
        Index("ix_jobs_embedding_hnsw", "embedding", postgresql_using="hnsw",
              postgresql_ops={"embedding": "vector_cosine_ops"}),
    )

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)

    title = Column(String(200), nullable=False)
    location = Column(String(100), nullable=True)
    experience = Column(String(50), nullable=True)      # e.g. "2-4 years"
    description = Column(Text, nullable=True)           # the JD
    source_url = Column(String(500), nullable=True)     # where the opening was seen
    # AI: the JD as 1024 numbers (Voyage voyage-4, Step 20 t8), made on the server.
    # NULL until then. embedding_model says which model + prefix made it, so 
    # vectors from different models are never compared
    embedding = Column(Vector(1024), nullable=True)
    embedding_model = Column(String(100), nullable=True)
    # Skills the AI found in the JD (Step 21), checked against the JD text by the code:
    # {"required": ["Python", "Spark"], "bonus": ["Kubernetes"]}. NULL = not read yet:
    # the match score then uses the plain skill list (app/ai/skills.py).
    skills = Column(JSONB, nullable=True)
    skills_model = Column(String(100), nullable=True)

    status = Column(String(20), nullable=False, default="pending", server_default="pending", index=True)

    submitted_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    reviewed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    reject_reason = Column(String(300), nullable=True)

    approved_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# The statuses a user can give a job, in the order a job hunt usually goes
APPLICATION_STATUSES = ("saved", "emailed", "applied", "interview", "offer", "rejected")


class JobApplication(Base):
    """
    One user's progress on one job: the application tracker.

    No row:  the user isn't tracking that job.
    status:  any of APPLICATION_STATUSES; the user may move it forward or back.
             Sending emails for the job sets "emailed", but only over no status or "saved".
    Admins see everyone's; other users see only their own.
    """

    __tablename__ = "job_applications"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_job_applications_user_job"),         # one status per user per job
        CheckConstraint(
            "status IN ('saved', 'emailed', 'applied', 'interview', 'offer', 'rejected')",
            name ="ck_job_applications_status",
        )
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(20), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

# An upload's journey: the AI reads it, the uploader checks it, an admin decides
EXTRACTION_STATUSES = ("queued", "processing", "done", "failed", "submitted", "approved", "rejected", "discarded")
DRAFT_STATUSES = ("queued", "processing", "done", "failed")    # an email draft: no admin review, the user reviews it
AI_CONSENT_ACTIONS = ("granted", "withdrawn")                   # a user's answer to the AI terms

class ExtractionJob(Base):
    """
    One upload (screenshots, a PDF or pasted text) for the AI to read.

    status:  queued -> processing -> done -> submitted -> approved or rejected
             processing -> failed after 3 tries; done -> discarded by the uploader
    The table is the queue: the laptop worker claims the oldest queued job and
    holds it with a lease (locked_at); a lease that runs out puts it back.
    Until an admin approves it, only the uploader and admins can see it.
    """

    __tablename__ = "extraction_jobs"
    __table_args__ = (
        CheckConstraint(f"status IN {EXTRACTION_STATUSES}", name="ck_extraction_jobs_status"),
        CheckConstraint("file_keys IS NOT NULL OR text IS NOT NULL", name="ck_extraction_jobs_input"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(20), nullable=False, default="queued", server_default="queued", index=True)

    # What was uploaded: files in S3, or pasted text
    file_keys = Column(JSONB, nullable=True)                    # S3 keys: up to 4 screenshots or 1 PDF
    file_names = Column(JSONB, nullable=True)                   # the names on the user's device, for display
    text = Column(Text, nullable=True)
    file_hash = Column(String(64), nullable=True, index=True)   # SHA-256: the same upload twice is caught

    # The worker's lease
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    locked_at = Column(DateTime(timezone=True), nullable=True)
    locked_by = Column(String(100), nullable=True)              # which worker holds it
    error = Column(String(500), nullable=True)                  # why it failed, shown to the uploader

    # What the AI found (the raw reply is kept for audit and for comparing models)
    raw = Column(Text, nullable=True)
    result = Column(JSONB, nullable=True)                       # the cleaned result; the uploader's fixes are saved here
    warnings = Column(JSONB, nullable=True)
    source_kind = Column(String(10), nullable=True)             # images, text, pdf-text or pdf-scan
    model = Column(String(50), nullable=True)
    prompt_version = Column(String(30), nullable=True)
    tokens_in = Column(Integer, nullable=True)
    tokens_out = Column(Integer, nullable=True)
    seconds = Column(Float, nullable=True)

    # The review
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    reject_reason = Column(String(300), nullable=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)   # the job made on approval

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    finished_at = Column(DateTime(timezone=True), nullable=True)                  # when the AI finished


class JobContact(Base):
    """
    Which HRs posted or handle a job: one HR can have many jobs, one job many HRs.
    Set when an admin approves an upload, so a job shows who posted it even when
    the HR works for an agency and not for the hiring company.
    """

    __tablename__ = "job_contacts"

    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    contact_id = Column(Integer, ForeignKey("hr_contacts_v2.id", ondelete="CASCADE"), primary_key=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class WorkerToken(Base):
    """
    The key of one laptop worker (the AI reader). Like a GitHub token: shown
    once when made, only its SHA-256 is kept, it can be revoked without a
    restart, and last_used_at shows when that worker last asked for work.
    """

    __tablename__ = "worker_tokens"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False, unique=True)            # e.g. "saurabh-laptop"
    token_hash = Column(String(64), nullable=False, unique=True)       # SHA-256 of the token, never the token
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)         # set = the token stops working


class HRContactsV2(Base):
    """
    Fresh HR Contacts Table (v2).

    Stores the main HR contact information.

    NOTE:
    `email` and `phone` are intentionally kept here for now
    to avoid breaking existing data/application logic.

    They can be removed later after migration to:
        - HRContactEmail
        - HRContactPhone
    """

    __tablename__ = "hr_contacts_v2"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    name = Column(
        String,
        nullable=False
    )

    # Existing column - kept for backward compatibility
    email = Column(
        String,
        unique=True,
        nullable=False,
        index=True
    )

    title = Column(
        String,
        nullable=True
    )

    company = Column(
        String,
        nullable=True
    )

    # The company this contact works at (companies table). The `company`
    # text above stays until everything reads company_id (expand/contract)
    company_id = Column(
        Integer,
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    # Existing column - kept for backward compatibility
    phone = Column(
        String,
        nullable=True
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    # One contact -> multiple emails
    emails = relationship(
        "HRContactEmail",
        back_populates="contact",
        cascade="all, delete-orphan"
    )

    # One contact -> multiple phones
    phones = relationship(
        "HRContactPhone",
        back_populates="contact",
        cascade="all, delete-orphan"
    )


class HRContactEmail(Base):
    """
    Stores multiple email addresses for an HR contact.

    Example:

        HR Contact
            |
            +-- email1@gmail.com
            +-- email2@gmail.com
            +-- email3@gmail.com
    """

    __tablename__ = "hr_contact_emails"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    contact_id = Column(
        Integer,
        ForeignKey(
            "hr_contacts_v2.id",
            ondelete="CASCADE"
        ),
        nullable=False,
        index=True
    )

    email = Column(
        String,
        unique=True,
        nullable=False,
        index=True
    )

    is_primary = Column(
        Boolean,
        nullable=False,
        default=False
    )

    is_verified = Column(
        Boolean,
        nullable=False,
        default=False
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    contact = relationship(
        "HRContactsV2",
        back_populates="emails"
    )


class HRContactPhone(Base):
    """
    Stores multiple phone numbers for an HR contact.

    Example:

        HR Contact
            |
            +-- 9876543210
            +-- 9123456780
            +-- 9988776655
    """

    __tablename__ = "hr_contact_phones"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    contact_id = Column(
        Integer,
        ForeignKey(
            "hr_contacts_v2.id",
            ondelete="CASCADE"
        ),
        nullable=False,
        index=True
    )

    phone = Column(
        String,
        unique=True,
        nullable=False,
        index=True
    )

    is_primary = Column(
        Boolean,
        nullable=False,
        default=False
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    contact = relationship(
        "HRContactsV2",
        back_populates="phones"
    )


class EmailTransaction(Base):
    """
    Email Transaction Log Table.

    Persists audit records for every single email dispatch attempt.

    Columns:
        - request_id:
            Unique UUID identifier per email request context.

        - recipient_email:
            Recipient HR email address.

        - status:
            SUCCESS or FAILED.

        - error_code:
            Categorized failure code.

        - response_details:
            Human-readable success message or exception details.

        - created_at:
            Creation timestamp.
    """

    __tablename__ = "email_transactions"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    user_id = Column(Integer,ForeignKey("users.id",ondelete="CASCADE"),nullable=True,index=True)

    request_id = Column(
        String,
        unique=True,
        nullable=False,
        index=True
    )

    recipient_email = Column(
        String,
        nullable=False,
        index=True
    )

    status = Column(
        String,
        nullable=False
    )

    error_code = Column(
        String,
        nullable=True
    )

    response_details = Column(
        String,
        nullable=True
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    # The job opening this email was sent for, if any (Jobs page -> Send)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True)

    user = relationship("User", back_populates="email_transactions")

class RevokedRefreshToken(Base):
    """
    Tracks refresh tokens that have been revoked (e.g. vai logout).
    Checked by /auth/refresh before issuing a new access token --
    access tokens themselves are never checked here, they simply
    expire naturally on their own short TTL (the accepted industry
    tradeoff for stateless JWRs).
    """

    __tablename__ = "revoked_refresh_tokens"

    id = Column(Integer, primary_key=True, index=True)
    jti = Column(String, unique=True, nullable=False, index=True)
    revoked_at = Column(DateTime(timezone=True), server_default=func.now())


class UserSenderProfile(Base):
    """
    Pre-User Sender Details.

    A set of "about me" details a user sends cold emails with: the job 
    they wantm years of experience, skills and LinkedIn. User can keep
    several (e.g. one per kind of role) and pick one when sending;
     `is_default` is the one picked first. `skills` is stored 
     comma-separated ("Python, FaspAPI"). 
    """
    __tablename__ = "user_sender_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id",ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=False)
    job_position = Column(String,nullable=False)
    experience_years = Column(Float,nullable=False)
    skills = Column(String,nullable=False)
    linkedin_url = Column(String,nullable=True)
    is_default = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True),server_default=func.now())


class AdminTestMode(Base):
    """
    An Admin's test Switch.

    While `enabled`, that admin's sends only may only go to `test_emails`
    (comma-seoarated), so features can be tried without eamiling real 
    recruiters. Regular users never have a row and are never affected.
    """
    __tablename__ = "admin_test_modes"

    user_id = Column(Integer,ForeignKey("users.id",ondelete="CASCADE"),primary_key=True)
    enabled = Column(Boolean,nullable=False, default=True)
    test_emails = Column(String, nullable=False,default="")
    updated_at = Column(DateTime(timezone=True),server_default=func.now(), onupdate=func.now())


class EmailSendDetail(Base):
    """
        What one email from the Send page said, saved when it is sent so History
        keeps showing it after the contact, template or resume changes.
        One row per email_transactions row (same request_id).

        message_id is the email's Message-ID header. A recruiter's reply carries
        it in In-Reply-To, so replies can be matched to this email later.
    """

    __tablename__ = "email_send_details"

    id = Column(Integer, primary_key=True, index=True)
    request_id = Column(String, ForeignKey("email_transactions.request_id", ondelete="CASCADE"), unique=True, nullable=False,index=True)
    contact_name = Column(String, nullable=False)
    company = Column(String, nullable=True)
    subject = Column(String, nullable=False)
    body = Column(Text, nullable=False)
    template_name = Column(String,nullable=True)
    resume_version = Column(Integer,nullable=True)
    message_id = Column(String, nullable=True, index=True)


class OAuthLoginCode(Base):
    """
    One-time codes  handed to the frontend after Google sign-in, so tokens 
    never appear in a URL. The frontend trades a code for tokens at 
    /auth/google/exchange. Stored hashed; valid for 60 seconds, once.
    """

    __tablename__ = "oauth_login_codes"

    id = Column(Integer, primary_key=True, index=True)
    code_hash = Column(String, unique=True, nullable=False,index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)


class TextChunk(Base):
    """
    A piece of a resume or of a job description, for RAG (Step 20).

    Exactly one of resume_id / job_id is set. The server cuts the text into
    chunks (by headings, else ~600 characters with overlap); Voyage fills
    `embedding` on the server (Step 20 t8), like jobs.embedding. A new resume or an
    edited JD replaces its chunks, so a chunk never outlives its text.
    """
    __tablename__ = "text_chunks"
    __table_args__ = (
        # exactly one owner: a resume OR a job
        CheckConstraint("(resume_id IS NULL) <> (job_id IS NULL)", name="ck_text_chunks_one_owner"),
        # no two chunks in the same place of the same text 
        UniqueConstraint("resume_id", "position", name="uq_text_chunks_resume_position"),
        UniqueConstraint("job_id", "position", name="uq_text_chunks_job_position"),
        # nearest chunks by cosine distance (the <=> operator)
        Index("ix_text_chunks_embedding_hnsw", "embedding", postgresql_using="hnsw", 
              postgresql_ops={"embedding":"vector_cosine_ops"})
    )
    id = Column(Integer, primary_key=True)
    resume_id = Column(Integer, ForeignKey("user_resumes.id",ondelete="CASCADE"), nullable=True, index=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=True, index=True)
    position = Column(Integer, nullable=False)                      # 0, 1, 2... in reading order
    heading = Column(String(100), nullable=True)                    # "Projects", "Requirements"; NULL for size-cut chunks
    text = Column(Text, nullable=False)
    embedding = Column(Vector(1024), nullable=True)                        # 1024 numbers, made by Voyage on the server
    embedding_model = Column(String(100), nullable=True)            # e.g. "voyage-4/document"
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)    
    

class AppSetting(Base):
    """
    App-wide settings an admin can change without a deploy (Step 20 t8), one row per key.

    ai_enabled: false turns off all cloud AI (Gemini drafts and Voyage vectors) at once,
    e.g. if a free limit runs out or something looks wrong. No row = the default (on).
    """
    __tablename__ = "app_settings"

    key = Column(String(50), primary_key=True)
    value = Column(JSONB, nullable=False)                       # true/false now; JSON so later settings can be numbers or lists
    updated_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class EmailDraft(Base):
    """
    One AI cold-email draft for one job (Step 20 t4).

    status:  queued -> processing -> done, or failed after 3 tries
    The table is the queue, like extraction_jobs: the laptop worker claims the
    oldest queued draft and holds it with a lease (locked_at). The worker writes
    it from the resume pieces; the user always reviews it before anything is sent.
    """

    __tablename__ = "email_drafts"
    __table_args__ = (
        CheckConstraint(f"status IN {DRAFT_STATUSES}", name="ck_email_drafts_status"),             # blank 1: the constant you just added
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)   # blank 2: job deleted -> its drafts go too
    resume_id = Column(Integer, ForeignKey("user_resumes.id", ondelete="CASCADE"), nullable=False)
    status = Column(String(20), nullable=False, default="queued", server_default="queued", index=True)  # blank 3: a new draft waits

    # The worker's lease (same as extraction_jobs)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    locked_at = Column(DateTime(timezone=True), nullable=True)
    locked_by = Column(String(100), nullable=True)
    error = Column(String(500), nullable=True)                  # why it failed, shown to the user

    # What the model was given and what it wrote
    pieces = Column(JSONB, nullable=True)                      # blank 4: a copy of the pieces [c1]..[cN] (a list of dicts)
    subject = Column(String(200), nullable=True)
    body = Column(Text, nullable=True)                          # with [cN] marks; HR gets clean(body)
    problems = Column(JSONB, nullable=True)                     # the checks' warnings, shown at review
    model = Column(String(50), nullable=True)
    seconds = Column(Float, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)       # blank 5: always filled
    finished_at = Column(DateTime(timezone=True), nullable=True)


class AiConsent(Base):
    """
    Every yes or no a user gives to the AI terms (Step 21 t6), one new row each time.
    Rows are never changed or deleted (an audit log): the user's newest row is their answer now.
    terms_version says which terms they answered; new terms (v2) need a new yes.
    """
    __tablename__ = "ai_consents"
    __table_args__ = (
        CheckConstraint(f"action IN {AI_CONSENT_ACTIONS}", name="ck_ai_consents_action"),
        Index("ix_ai_consents_user_newest", "user_id", "id"),     # "this user's newest row" stays fast
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)        # user deleted -> their rows go too
    action = Column(String(10), nullable=False)                                                  # granted | withdrawn
    terms_version = Column(String(30), nullable=False)                                           # "v1", "v2"...
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
