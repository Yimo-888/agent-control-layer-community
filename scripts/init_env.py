"""Create a private local environment once. Preserve it across container restarts."""

import os
import secrets
from pathlib import Path

if __name__ == "__main__":
    env = Path(".env.example").read_text()
    for key in ("SECRET_KEY", "POSTGRES_PASSWORD", "POSTGRES_APP_PASSWORD", "SHOPIFY_APP_SECRET"):
        env = env.replace(f"{key}=\n", f"{key}={secrets.token_urlsafe(48)}\n")
    try:
        fd = os.open(".env", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        print("Keeping existing .env")
    else:
        with os.fdopen(fd, "w") as file:
            file.write(env)
