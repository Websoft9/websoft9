from fastapi import APIRouter

from src.core.exception import CustomException
from src.schemas.domainCheck import (
    DomainCheckRequest,
    DomainCheckResponse,
    DomainCheckResult,
    DomainExpected,
    DomainRecords,
)
from src.schemas.errorResponse import ErrorResponse
from src.services import domain_check

router = APIRouter()


@router.post(
    "/domains/check",
    response_model=DomainCheckResponse,
    summary="Check domain resolution",
    description=(
        "Verify that the given hostnames point at this platform. The check is advisory: "
        "environments without outbound DNS answer with 'skipped' instead of failing."
    ),
    responses={400: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)
def check_domains(payload: DomainCheckRequest):
    if len(payload.domains) > 20:
        raise CustomException(400, "Invalid Request", "At most 20 domains can be checked at once.")

    expected, results = domain_check.check_domains(
        payload.domains,
        expected_host=payload.expected_host,
        exclude_app=payload.exclude_app,
        fresh=payload.fresh,
        exclude_proxy_id=payload.exclude_proxy_id,
        availability_only=payload.availability_only,
    )

    return DomainCheckResponse(
        expected=DomainExpected(
            host=expected.host,
            ips=sorted(expected.addresses),
            source=expected.source,
        ),
        results=[
            DomainCheckResult(
                domain=domain,
                status=status,
                records=DomainRecords(a=records.a, aaaa=records.aaaa, cname=records.cname),
                message=message,
                resolver=records.resolver,
            )
            for domain, status, records, message in results
        ],
    )
