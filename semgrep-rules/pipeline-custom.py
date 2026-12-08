# Test file for semgrep-rules/pipeline-custom.yml (python rules)
import logging
import os

logger = logging.getLogger(__name__)

# ruleid: techmarket-secret-read-from-environ
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY")
# ruleid: techmarket-secret-read-from-environ
JWT_KEY = os.environ["JWT_SIGNING_KEY"]
# ruleid: techmarket-secret-read-from-environ
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
# ok: techmarket-secret-read-from-environ
DEBUG = os.environ.get("DJANGO_DEBUG", "False")
# ok: techmarket-secret-read-from-environ
SECRET_KEY = secret("DJANGO_SECRET_KEY", required=True)


def login(username, password, token):
    # ruleid: techmarket-secret-in-log
    logger.info("login attempt %s %s", username, password)
    # ruleid: techmarket-secret-in-log
    logger.debug(f"issued token={token}")
    # ruleid: techmarket-secret-in-log
    print("secret_id:", secret_id)
    # ok: techmarket-secret-in-log
    logger.info("login attempt for user %s", username)
