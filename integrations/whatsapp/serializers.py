from rest_framework import serializers

from .bus import COMMANDS


class ControlSerializer(serializers.Serializer):
    command = serializers.ChoiceField(choices=sorted(COMMANDS))


class TestMessageSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    text = serializers.CharField(max_length=1000, default="Test message from PG Rent Automation.")


class ManualMessageSerializer(serializers.Serializer):
    tenant_id = serializers.IntegerField()
    text = serializers.CharField(max_length=2000)
    rent_record_id = serializers.IntegerField(required=False)


class AutomationSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["enable", "disable", "pause", "resume"])
