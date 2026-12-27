"""
===============================================================================
Application Configuration (config.py)
===============================================================================
Loads environment variables from `.env` using `python-dotenv` and defines
global configuration constants for SMTP mail settings, directory paths,
external URLs, resume attachment paths, and security tokens.
===============================================================================
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from local `.env` file into system environment
load_dotenv()

# -----------------------------------------------------------------------------
# SMTP Mailer Settings
# -----------------------------------------------------------------------------
SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", 587))
EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")

# -----------------------------------------------------------------------------
# Social Profiles & Portfolio Links
# -----------------------------------------------------------------------------
linkedin_1 = os.getenv("linkedin_1", 'https://www.linkedin.com/in/saurabh-amrutkar-0a07b5179/')
linkedin_2 = os.getenv("linkedin_2", "https://www.linkedin.com/in/saurabh-amrutkar-11b923278/") 
LINKEDIN_URL = os.getenv("LINKEDIN_URL", linkedin_2)

# -----------------------------------------------------------------------------
# Base Directories & Resource Paths
# -----------------------------------------------------------------------------
# BASE_DIR points to the `/app` directory
BASE_DIR = Path(__file__).resolve().parent.parent

# Absolute path to applicant resume file attached during cold emailing
RESUME_PATH = BASE_DIR / "resumes" / "Saurabh_Amrutkar_Resume.pdf"

# Directory where Jinja2 email HTML/Text templates reside (`/app/templates`)
TEMPLATE_DIR = BASE_DIR / "templates"

# Feature Flag: Set True to send emails ONLY to hardcoded test recipients (safeguard)
USE_DUMMY_HR = False

# -----------------------------------------------------------------------------
# Monitoring
# -----------------------------------------------------------------------------
# SENTRY_DSN empty = Sentry off (local). APP_ENV labels errors in Sentry.
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
APP_ENV = os.getenv("APP_ENV", "development")


# -----------------------------------------------------------------------------
# AUTH / JWT / OTP Configuration
# -----------------------------------------------------------------------------
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", None)
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
OTP_EXPIRE_MINUTES = int(os.getenv("OTP_EXPIRE_MINUTES", 10))
SIGNUP_TOKEN_EXPIRE_MINUTES = int(os.getenv("SIGNUP_TOKEN_EXPIRE_MINUTES", 15))
OTP_MAX_ATTEMPTS = int(os.getenv("OTP_MAX_ATTEMPTS", 5))
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", 30))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", 7))
ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY", None)

# -----------------------------------------------------------------------------
# AWS S3 Configuration (Resume Storage)
# -----------------------------------------------------------------------------
AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", None)
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", None)
AWS_REGION = os.getenv("AWS_REGION", "ap-south-1")
S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", None)

# The bucket name is always required
if not S3_BUCKET_NAME:
    raise RuntimeError("S3_BUCKET_NAME is not set. Please specify it in your .env file")

# AWS keys are optional:
#   - laptop: put both keys in .env
#   - EC2 server: leave both out, boto3 then uses the server's IAM role
# Only one of the two set is always a mistake, so stop early.
if bool(AWS_ACCESS_KEY_ID) != bool(AWS_SECRET_ACCESS_KEY):
    raise RuntimeError("Set both AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY, or neither (to use the EC2 IAM role).")



# Ensure application refuses to start if JWT SECRET KEY environment variable is missing
if not JWT_SECRET_KEY:
    raise RuntimeError("JWT secret key is not set. Please specify JWT_SECRET_KEY in your .env file.")

# Ensure application refuses to start if ENCRYPTION_KEY environment variable is missing
if not ENCRYPTION_KEY:
    raise RuntimeError("Encryption key is not set. Please specify ENCRYPTION_KEY in your .env file.")


# -----------------------------------------------------------------------------
# Google OAuth Configuration
# -----------------------------------------------------------------------------

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID",None)
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", None)
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI",None)
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")

# The refresh-token cookie is sent only overv HTTPS. Browsers treat
# http://localhost as secure too, so this can stay tue in development.
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true").lower() == "true"

# Ensure application refuses to start if Google OAuth credentials are missing
if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET or not GOOGLE_REDIRECT_URI:
    raise RuntimeError("Google OAuth credentials are not fully set. Please specify GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, and GOOGLE_REDIRECT_URI in your .env file.")




# -----------------------------------------------------------------------------
# AI extractor (reads HR contacts and jobs from screenshots, text and PDFs)
# -----------------------------------------------------------------------------
# Which model does the reading. "ollama" (the default) = a local model, run by the
# laptop worker. "gemini" = the server reads each upload right away (Step 21 t8);
# the server's .env sets it. Uploads can't be scrubbed: the consent card says so.
VISION_PROVIDER = os.getenv("VISION_PROVIDER", "ollama")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
# 7b, measured on 9 real posts: 91% of fields right and every email read correctly,
# against 70% and 2 of 5 emails misread from images for 3b (scripts/eval_extract.py).
# It needs ~9 GB of free RAM and takes ~3.5 minutes per screenshot on the laptop.
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5vl:7b")

# -----------------------------------------------------------------------------
# Cloud AI for email drafts (Step 20 t8): runs on the server, so the laptop can be off
# -----------------------------------------------------------------------------
# Gemini free tier: no card needed, but Google may keep what we send, so the text
# is scrubbed first (app/ai/scrub.py). The key lives only in the server's .env
# (and in $env: on the laptop for a try); never in git, never in chat.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
# A fixed version, not "gemini-flash-lite-latest": Google can swap what "latest"
# points to, and drafts would change for no reason. Flash-Lite has the biggest free
# daily limit. C3 probe (fake data): JSON schema kept, 2.2 s, 314 tokens in / 285 out.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
# Which provider writes drafts (a name in app/ai/providers.PROVIDERS). "ollama" still
# works for a try on the laptop; switching to a paid model later is this one setting.
DRAFT_PROVIDER = os.getenv("DRAFT_PROVIDER", "gemini")
# AI drafts one user may ask for per day (India time). Gemini's free tier allows about
# 500 requests a day for the whole app, so 10 each leaves room for ~50 active users.
DAILY_DRAFT_LIMIT = int(os.getenv("DAILY_DRAFT_LIMIT", "10"))

# Voyage AI makes the vectors (app/ai/embeddings.py), also on the server. Free tier,
# no card: it may keep what we send, so texts are scrubbed first. Same key rules.
VOYAGE_API_KEY = os.getenv("VOYAGE_API_KEY", "")
