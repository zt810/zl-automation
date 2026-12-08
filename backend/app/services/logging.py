import uuid
from sqlalchemy.orm import Session
from ..models import ActivityLog

def log(db: Session, event_type: str, message: str, level: str = "info", entity_type: str = "", entity_id: str = ""):
    db.add(ActivityLog(id=str(uuid.uuid4()), level=level, event_type=event_type, message=message, entity_type=entity_type, entity_id=entity_id))
