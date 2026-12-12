"""Audit event output shape (read-only)."""

from rest_framework import serializers


class AuditEventSerializer(serializers.Serializer):
    id = serializers.CharField(source="pk")
    occurred_at = serializers.DateTimeField()
    actor = serializers.SerializerMethodField()
    actor_type = serializers.CharField()
    action = serializers.CharField()
    outcome = serializers.CharField()
    target_type = serializers.CharField()
    target_id = serializers.CharField()
    ip_address = serializers.CharField(allow_null=True)
    metadata = serializers.JSONField()

    def get_actor(self, event):
        if event.actor_id is None:
            return None
        return {"id": str(event.actor_id), "email": event.actor.email}
