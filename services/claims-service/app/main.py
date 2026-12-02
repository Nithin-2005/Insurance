"""Claims Service. Consumes payment-events (claim payout completed -> mark claim paid)."""
import uuid

from insureflow_common.app import create_app
from insureflow_common.config import ServiceSettings
from insureflow_common.db import Database
from insureflow_common.events import TOPIC_PAYMENT, Event
from insureflow_common.http import ServiceClient

from .api import router
from .domain import AzureBlobStore, LocalBlobStore
from .models import Claim, ClaimEvent, Outbox

settings = ServiceSettings(service_name="claims-service")
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)


async def on_payment(evt: Event) -> None:
    if evt.type != "insureflow.payment.payout_completed.v1":
        return
    async with db.sessionmaker() as s:
        c = await s.get(Claim, uuid.UUID(evt.data["claim_id"]))
        if c and c.status == "approved":  # idempotent
            c.events.append(ClaimEvent(from_status=c.status, to_status="paid", actor_type="system",
                                       note=f"Payout {evt.data.get('transaction_ref')}"))
            c.status = "paid"
            await s.commit()


async def startup(app) -> None:
    app.state.policy_client = ServiceClient(settings.policy_service_url)
    app.state.ai_client = ServiceClient(settings.ai_service_url, timeout=5.0, retries=0)
    app.state.blob = (AzureBlobStore(settings.blob_account_url, "claim-evidence") if settings.blob_account_url
                      else LocalBlobStore())
    app.state.bus.subscribe(TOPIC_PAYMENT, on_payment)


app = create_app(settings, title="InsureFlow Claims Service", routers=[router], db=db, on_startup=startup, outbox_model=Outbox)
