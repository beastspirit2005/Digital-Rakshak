import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from guardian_app.db.session import Base


class NotificationChannel(str, enum.Enum):
    EMAIL = "EMAIL"
    SMS = "SMS"
    WEBHOOK = "WEBHOOK"
    UI = "UI"
    SLACK = "SLACK"


class NotificationPriority(str, enum.Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class NotificationStatus(str, enum.Enum):
    PENDING = "PENDING"
    SENT = "SENT"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class GuardianNotification(Base):
    __tablename__ = "guardian_notifications"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    incident_id = Column(
        UUID(as_uuid=True),
        ForeignKey("guardian_incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    channel = Column(String(20), nullable=False)
    priority = Column(String(10), nullable=False, default=NotificationPriority.MEDIUM.value)
    recipient = Column(String(255), nullable=True)
    subject = Column(String(255), nullable=True)
    message = Column(Text, nullable=False)

    status = Column(String(20), nullable=False, default=NotificationStatus.PENDING.value)

    sent_at = Column(DateTime(timezone=True), nullable=True)
    acknowledged_at = Column(DateTime(timezone=True), nullable=True)
    acknowledged_by_id = Column(UUID(as_uuid=True), nullable=True)
    acknowledged_by_email = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    incident = relationship("GuardianIncident", back_populates="notifications")

    def __init__(self, **kwargs):
        if "body" in kwargs and "message" not in kwargs:
            kwargs["message"] = kwargs.pop("body")
        else:
            kwargs.pop("body", None)
        super().__init__(**kwargs)

    @property
    def body(self) -> str:
        return self.message

    @body.setter
    def body(self, value: str) -> None:
        self.message = value

    __table_args__ = (
        Index("ix_guardian_notifications_status", "status", "created_at"),
        Index("ix_guardian_notifications_incident", "incident_id"),
        Index("ix_guardian_notifications_channel", "channel"),
    )
