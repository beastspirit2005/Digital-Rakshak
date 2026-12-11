"""
Guardian Notification Model
============================
Tracks every admin/on-call alert dispatched by the Escalation Engine.
Supports multi-channel delivery with acknowledgement tracking.
"""

import uuid
import enum
from datetime import datetime, timezone

from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from infrastructure.db.session import Base


class NotificationChannel(str, enum.Enum):
    EMAIL   = "EMAIL"
    SMS     = "SMS"
    WEBHOOK = "WEBHOOK"
    UI      = "UI"       # In-app notification bell
    SLACK   = "SLACK"


class NotificationPriority(str, enum.Enum):
    CRITICAL = "CRITICAL"
    HIGH     = "HIGH"
    MEDIUM   = "MEDIUM"
    LOW      = "LOW"


class NotificationStatus(str, enum.Enum):
    PENDING   = "PENDING"
    SENT      = "SENT"
    DELIVERED = "DELIVERED"
    FAILED    = "FAILED"
    SKIPPED   = "SKIPPED"   # Deduplication suppressed a duplicate


class GuardianNotification(Base):
    """
    Single notification dispatch record.

    The Escalation Engine creates one record per channel per incident alert.
    Deduplication logic prevents creating duplicate records for the same
    (incident_id, channel) pair within a cooldown window.
    """

    __tablename__ = "guardian_notifications"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    incident_id = Column(UUID(as_uuid=True),
                         ForeignKey("guardian_incidents.id", ondelete="CASCADE"),
                         nullable=False, index=True)

    channel     = Column(String(20), nullable=False)   # NotificationChannel value
    priority    = Column(String(10), nullable=False, default=NotificationPriority.MEDIUM.value)
    recipient   = Column(String(255), nullable=True)   # email / phone / webhook URL
    subject     = Column(String(255), nullable=True)
    message     = Column(Text, nullable=False)

    status       = Column(String(20), nullable=False, default=NotificationStatus.PENDING.value)

    sent_at          = Column(DateTime(timezone=True), nullable=True)
    acknowledged_at  = Column(DateTime(timezone=True), nullable=True)
    acknowledged_by  = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at       = Column(DateTime(timezone=True), nullable=False,
                              default=lambda: datetime.now(timezone.utc))

    def __init__(self, **kwargs):
        if "body" in kwargs and "message" not in kwargs:
            kwargs["message"] = kwargs.pop("body")
        else:
            kwargs.pop("body", None)
        super().__init__(**kwargs)

    @property
    def body(self) -> str:
        """Backward-compatible alias for `message`."""
        return self.message

    @body.setter
    def body(self, value: str) -> None:
        self.message = value

    # Relationships
    incident = relationship("GuardianIncident", back_populates="notifications")

    __table_args__ = (
        Index("ix_guardian_notifications_status",   "status", "created_at"),
        Index("ix_guardian_notifications_incident", "incident_id"),
        Index("ix_guardian_notifications_channel",  "channel"),
    )

    def __repr__(self) -> str:
        return (
            f"<GuardianNotification channel={self.channel!r} "
            f"priority={self.priority} status={self.status}>"
        )
