from rest_framework import serializers
from workflow.models import ApprovelWorkflow, Action
from requests.models import RequestType
from workflow.services.approval_workflow_service import ApprovalWorkflowService


class CreateApprovalWorkflowSerializer(serializers.ModelSerializer):
    """
    Create an approval workflow draft.
    """

    request_type = serializers.CharField()

    class Meta:
        model = ApprovelWorkflow
        fields = ["request_type", "initial_status"]

    def validate(self, attrs):
        request_type_code = attrs.get("request_type")
        request_type = RequestType.objects.filter(code=request_type_code).first()
        if not request_type:
            raise serializers.ValidationError("Request type not found")
        attrs["request_type"] = request_type
        return attrs

    def create(self, validated_data):
        return ApprovalWorkflowService().create_workflow(validated_data)


class CreateActionSerializer(serializers.ModelSerializer):
    """
    Create an action.
    """

    class Meta:
        model = Action
        fields = ["type", "name_en", "name_ar"]
