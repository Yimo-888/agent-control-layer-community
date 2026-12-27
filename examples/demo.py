"""Local-only interactive demo. Create a fresh tenant and serve it on loopback."""

import os
import secrets
from decimal import Decimal
from threading import Thread
from time import sleep
from uuid import uuid4
from wsgiref.simple_server import make_server

from django.db import transaction

from config.language import console_translation
from examples.agent import run
from sdk.client import Control

URL = "http://127.0.0.1:8000"


@transaction.atomic
def provision() -> tuple[str, str, str]:
    """Create an isolated demo tenant without changing any existing account."""
    from accounts.models import Company, Role, User
    from agents.models import Agent, Status
    from agents.services import set_status
    from runtime.models import ModelPrice
    from runtime.pricing import add_price
    from runtime.schema import Policy
    from runtime.services import configure

    username = f"demo-{secrets.token_hex(5)}"
    password = secrets.token_urlsafe(18)
    company = Company.objects.create(name=username)
    admin = User.objects.create_user(username, password=password, company=company, role=Role.ADMIN)
    agent = Agent.objects.create(company=company, name="Catalog agent")
    fields = {"item": {"type": "integer", "minimum": 1}}
    policy = Policy.model_validate({"reads": {"catalog": fields, "archive": fields}})
    add_price(
        company,
        admin,
        ModelPrice(provider="demo", model="demo", input_price=Decimal(1), output_price=Decimal(4)),
    )
    configure(agent, admin, "policy", policy, default_provider="demo")
    set_status(agent, Status.ACTIVE, admin)
    return username, password, configure(agent, admin, "rotate")


def main() -> None:
    """Bind before creating credentials. Use the restricted database role."""
    _ = console_translation()
    if (os.getenv("DEBUG"), os.getenv("POSTGRES_HOST"), os.getenv("POSTGRES_DB")) != (
        "1",
        "127.0.0.1",
        "control_community",
    ):
        raise SystemExit(_("Use the local demo configuration only"))
    os.environ["POSTGRES_USER"] = os.environ["POSTGRES_APP_USER"]
    os.environ["POSTGRES_PASSWORD"] = os.environ["POSTGRES_APP_PASSWORD"]
    from config.wsgi import application

    with make_server("127.0.0.1", 8000, application) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            user, password, token = provision()
            control = Control(URL, token, uuid4())
            status = run(control)
            print(_("Open %(url)s") % {"url": f"{URL}/runs/"})
            print(_("Username"), user)
            print(_("Password"), password, flush=True)
            print(
                _("Select Catalog agent, then Use another source. Refresh to see the result."),
                flush=True,
            )
            while status == "waiting":
                sleep(2)
                if control.status()["status"] != "waiting":
                    status = run(control)
            print(
                _("Task %(status)s. Press Ctrl+C to close the demo.") % {"status": _(status)},
                flush=True,
            )
            thread.join()
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
