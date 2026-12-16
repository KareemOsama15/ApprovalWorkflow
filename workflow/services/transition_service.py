from typing import Dict, Any, Optional
from workflow.models import Transition, ApprovelWorkflow, WorkflowState
from rest_framework.exceptions import ValidationError
from workflow.services.action_service import ActionService
from workflow.services.approval_workflow_service import ApprovalWorkflowService
from django.db.models import QuerySet


class TransitionService:
    """
    Service for transitions related operations.
    """

    def __init__(self):
        self.action_service = ActionService()
        self.approval_workflow_service = ApprovalWorkflowService()

    def get_transition(self, filters: Dict[str, Any]) -> Optional[Transition]:
        """
        Get a transition by filters.
        """
        if not filters:
            raise ValidationError("Filters are required to get transition")

        matches_transitions: QuerySet[Transition] = list(
            Transition.objects.filter(**filters)[:2]
        )
        if len(matches_transitions) > 1:
            raise ValidationError(f"Multiple transitions found for filters: {filters}")
        return matches_transitions[0] if matches_transitions else None

    def create_workflow_transition(self, data: Dict[str, Any]) -> Transition:
        """
        Create a transition on a draft workflow.
        Pass workflow_id, or request_type to target that type's draft.
        """
        payload = dict(data)
        workflow = self._get_editable_workflow(payload)
        action = self.action_service.get_action(payload.pop("action", None))
        transition = Transition.objects.create(
            workflow=workflow,
            from_status_id=payload.get("from_status"),
            to_status_id=payload.get("to_status"),
            action=action,
            is_final=payload.get("is_final"),
        )
        return transition

    def update_workflow_transition(
        self, data: Dict[str, Any], transition_id: int
    ) -> Transition:
        """
        Update a transition on a draft workflow.
        """
        transition = self.get_transition({"id": transition_id})
        if not transition:
            raise ValidationError(f"Transition not found for id: {transition_id}")
        self.approval_workflow_service.assert_workflow_is_draft(transition.workflow)
        transition.action = self.action_service.get_action(data.get("action"))
        transition.from_status_id = data.get("from_status")
        transition.to_status_id = data.get("to_status")
        transition.is_final = data.get("is_final")
        transition.save(
            update_fields=[
                "action",
                "from_status",
                "to_status",
                "is_final",
            ]
        )
        return transition

    def _get_editable_workflow(self, data: Dict[str, Any]) -> ApprovelWorkflow:
        workflow_id = data.pop("workflow_id", None)
        request_type = data.pop("request_type", None)

        if workflow_id:
            workflow = self.approval_workflow_service.get_workflow({"id": workflow_id})
        elif request_type:
            workflow = self.approval_workflow_service.get_workflow(
                {
                    "request_type__code": request_type,
                    "state": WorkflowState.DRAFT,
                }
            )
        else:
            raise ValidationError(
                "workflow_id or request_type is required to create a transition"
            )

        self.approval_workflow_service.assert_workflow_is_draft(workflow)
        return workflow
