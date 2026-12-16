from django.db.models import F, QuerySet
from django.db import transaction
from requests.models import Request
from typing import Any, Dict, Optional, List
from requests.models import RequestSequence, RequestProduct
from workflow.models import Transition
import random
from workflow.services.action_service import ActionService
from workflow.services.approval_workflow_service import ApprovalWorkflowService
from workflow.services.transition_service import TransitionService
from workflow.models import Action
from rest_framework.exceptions import ValidationError


class RequestCommands:

    SEQUENCE_FORMAT = "REQ-{:06d}"

    def __init__(self):
        self.transition_service = TransitionService()
        self.approval_workflow_service = ApprovalWorkflowService()

    def create_request(self, data: Dict[str, Any]) -> Request:
        with transaction.atomic():
            products = data.pop("products", [])
            workflow = self.approval_workflow_service.get_published_workflow(
                data["type"]
            )
            data["number"] = self._generate_request_number()
            data["workflow"] = workflow
            data["status"] = workflow.initial_status
            request = Request.objects.create(**data)
            self.create_products(request, products)
            return request

    def create_request_approval(self, data: Dict[str, Any]) -> Request:
        request: Request = data["request"]
        action_type: str = data["action"]

        if not request.workflow:
            raise ValidationError(
                f"Request {request.number} has no pinned workflow edition"
            )

        action: Action = ActionService().get_action(action_type)
        transition: Optional[Transition] = self.transition_service.get_transition(
            filters={
                "workflow": request.workflow,
                "action": action,
                "from_status": request.status,
            }
        )
        if not transition:
            raise ValidationError(
                f"Transition not found for request {request.number} and action {action_type}"
            )
        self._update_request_status(request, transition)

        return request

    def create_products(self, request: Request, products: List[Dict[str, Any]]) -> None:
        for product in products:
            RequestProduct.objects.create(
                request=request,
                product_id=product["code"],
                asked_quantity=product["asked_quantity"],
            )

    def get_requests(self, filters: Dict[str, Any]) -> QuerySet[Request]:
        return Request.objects.select_related("type", "status", "workflow").filter(
            **filters
        )

    def update_requests_under_gfsa_review(self) -> None:
        requests = self.get_requests(filters={"status__code": 14})
        updated_requests = {}
        warnings = []
        for request in requests:
            action = "gfsa_action"
            status_id = random.choice([7, 9, 15])

            if not request.workflow:
                warnings.append(
                    f"Request {request.number} has no pinned workflow edition"
                )
                continue

            transition: Optional[Transition] = self.transition_service.get_transition(
                filters={
                    "workflow": request.workflow,
                    "action__type": action,
                    "from_status": request.status,
                    "to_status__code": status_id,
                }
            )
            if not transition:
                warnings.append(f"Request {request.number} not updated")
                continue

            self._update_request_status(request, transition)
            updated_requests[request.number] = status_id

        return updated_requests, warnings

    def _update_request_status(self, request: Request, transition: Transition) -> None:
        if request.status == transition.to_status:
            return
        request.status = transition.to_status
        request.save(update_fields=["status"])

    def _generate_request_number(self) -> str:
        last_request: Optional[RequestSequence] = (
            RequestSequence.objects.select_for_update().order_by("-sequence").first()
        )
        if last_request:
            last_seq = last_request.sequence
            last_request.sequence = F("sequence") + 1
            last_request.save()
            return self.SEQUENCE_FORMAT.format(last_seq + 1)
        else:
            RequestSequence.objects.create(sequence=1)
            return self.SEQUENCE_FORMAT.format(1)
