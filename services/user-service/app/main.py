from insureflow_common.app import create_app
from insureflow_common.config import ServiceSettings
from insureflow_common.db import Database

from .api import router
from .models import Outbox

settings = ServiceSettings(service_name="user-service")
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
app = create_app(settings, title="InsureFlow User Service", routers=[router], db=db, outbox_model=Outbox)
