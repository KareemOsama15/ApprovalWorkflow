from requests.models import RequestType, RequestStatus
from workflow.models import ApprovelWorkflow, Transition, WorkflowState
from rest_framework.exceptions import ValidationError
from typing import Dict, Any, Optional, List
from django.db import transaction
from django.db.models import Max


class ApprovalWorkflowService:
    """
    Service for approval workflows related operations.
    """

    def get_initial_status(self, request_type: RequestType) -> RequestStatus:
        """
        Get the initial status for the published workflow of a request type.
        """
        workflow = self.get_published_workflow(request_type)
        return workflow.initial_status

    def get_published_workflow(self, request_type: RequestType) -> ApprovelWorkflow:
        """
        Get the published workflow edition for a request type.
        Used when creating a new request.
        """
        workflow = ApprovelWorkflow.objects.filter(
            request_type=request_type, state=WorkflowState.PUBLISHED
        ).first()
        if not workflow:
            raise ValidationError(
                f"No published workflow found for request type: {request_type}"
            )
        return workflow

    def get_workflow(self, filters: Dict[str, Any]) -> ApprovelWorkflow:
        """
        Get a workflow by filters.
        """
        if not filters:
            raise ValidationError("Filters are required to get workflow")
        workflow = ApprovelWorkflow.objects.filter(**filters).first()
        if not workflow:
            raise ValidationError(f"No workflow found for filters: {filters}")
        return workflow

    def get_all_workflows(self) -> Dict[str, List[Dict[str, Any]]]:
        """
        Get all workflow editions grouped by request type.
        """
        return self._serialize_workflows()

    def get_workflow_for_request_type(
        self,
        request_type: str,
        version: Optional[int] = None,
        state: Optional[str] = None,
    ) -> Dict[str, List[Dict[str, Any]]]:
        filters: Dict[str, Any] = {"request_type__code": request_type}
        if version is not None:
            filters["version"] = version
        elif state:
            filters["state"] = state
        else:
            filters["state"] = WorkflowState.PUBLISHED

        workflows = self._serialize_workflows(filters=filters)
        if not workflows:
            raise ValidationError(f"No workflow found for request type: {request_type}")
        return workflows

    def create_workflow(self, data: Dict[str, Any]) -> ApprovelWorkflow:
        """
        Create a new draft edition. Version is next for that request type.
        """
        request_type: RequestType = data["request_type"]
        initial_status: RequestStatus = data["initial_status"]

        if ApprovelWorkflow.objects.filter(
            request_type=request_type, state=WorkflowState.DRAFT
        ).exists():
            raise ValidationError(
                "A draft already exists for this request type. "
                "Edit or publish it before creating another edition."
            )

        last_version = ApprovelWorkflow.objects.filter(
            request_type=request_type
        ).aggregate(Max("version"))["version__max"]
        version = (last_version or 0) + 1

        return ApprovelWorkflow.objects.create(
            request_type=request_type,
            initial_status=initial_status,
            version=version,
            state=WorkflowState.DRAFT,
        )

    @transaction.atomic
    def clone_workflow(self, workflow_id: int) -> ApprovelWorkflow:
        """
        Copy a workflow edition (usually published) into a new draft.
        """
        source = (
            ApprovelWorkflow.objects.select_related("request_type", "initial_status")
            .prefetch_related("transitions")
            .filter(pk=workflow_id)
            .first()
        )
        if not source:
            raise ValidationError(f"Workflow not found for id: {workflow_id}")

        if ApprovelWorkflow.objects.filter(
            request_type=source.request_type, state=WorkflowState.DRAFT
        ).exists():
            raise ValidationError(
                "A draft already exists for this request type. "
                "Publish or discard it before cloning another edition."
            )

        last_version = ApprovelWorkflow.objects.filter(
            request_type=source.request_type
        ).aggregate(Max("version"))["version__max"]

        clone = ApprovelWorkflow.objects.create(
            request_type=source.request_type,
            initial_status=source.initial_status,
            version=(last_version or 0) + 1,
            state=WorkflowState.DRAFT,
        )

        Transition.objects.bulk_create(
            [
                Transition(
                    workflow=clone,
                    from_status=transition.from_status,
                    to_status=transition.to_status,
                    action=transition.action,
                    is_final=transition.is_final,
                )
                for transition in source.transitions.all()
            ]
        )
        return clone

    @transaction.atomic
    def publish_workflow(self, workflow_id: int) -> ApprovelWorkflow:
        """
        Publish a draft. The current published edition becomes archived.
        In-flight requests stay on the archived edition.
        """
        workflow = (
            ApprovelWorkflow.objects.select_for_update()
            .filter(pk=workflow_id)
            .first()
        )
        if not workflow:
            raise ValidationError(f"Workflow not found for id: {workflow_id}")
        if not workflow.is_draft:
            raise ValidationError("Only draft workflows can be published")

        ApprovelWorkflow.objects.filter(
            request_type=workflow.request_type,
            state=WorkflowState.PUBLISHED,
        ).update(state=WorkflowState.ARCHIVED)

        workflow.state = WorkflowState.PUBLISHED
        workflow.save(update_fields=["state", "updated_at"])
        return workflow

    def assert_workflow_is_draft(self, workflow: ApprovelWorkflow) -> None:
        if not workflow.is_draft:
            raise ValidationError(
                f"Workflow {workflow} is {workflow.state}. "
                "Clone it to a draft before adding or changing transitions."
            )

    def _serialize_workflows(
        self, filters: Optional[Dict[str, Any]] = None
    ) -> Dict[str, List[Dict[str, Any]]]:
        workflows = (
            ApprovelWorkflow.objects.filter(**(filters or {}))
            .select_related("request_type", "initial_status")
            .prefetch_related(
                "transitions__action",
                "transitions__from_status",
                "transitions__to_status",
            )
            .order_by("request_type__name_en", "version")
        )

        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for workflow in workflows:
            grouped.setdefault(workflow.request_type.name_en, []).append(
                {
                    "id": workflow.id,
                    "version": workflow.version,
                    "state": workflow.state,
                    "initial_status_name_en": workflow.initial_status.name_en,
                    "transitions": [
                        {
                            "id": transition.id,
                            "action_name_en": transition.action.name_en,
                            "from_status_name_en": transition.from_status.name_en,
                            "to_status_name_en": transition.to_status.name_en,
                            "is_final_status": transition.is_final,
                        }
                        for transition in workflow.transitions.all()
                    ],
                }
            )
        return grouped
