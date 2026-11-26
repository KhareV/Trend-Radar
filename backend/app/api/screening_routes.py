"""Bounded typed P08 fixture API; no client SQL or provider activation."""
import json
from fastapi import APIRouter, HTTPException, Request
from fastapi.routing import APIRoute
from fastapi.exceptions import RequestValidationError
from app.screening.ast import EvaluationRequest, ScreeningEnvelope, ScreeningError
from app.screening.evaluator import evaluate
from app.screening.validator import LIMITS, validate
from app.serving.service import ServingError, configured_store


ENVELOPE_ALLOWANCE=4096


def error(exc):
    return HTTPException(exc.status,detail={'schema_version':'P05_V1','code':exc.code})


def unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key]=value
    return result


class BoundedRoute(APIRoute):
    def get_route_handler(self):
        original=super().get_route_handler()
        async def bounded(request):
            content=bytearray()
            async for chunk in request.stream():
                content.extend(chunk)
                # The screen itself is capped by the validator at LIMITS['bytes'];
                # the transport allows a fixed allowance for the pin envelope.
                if len(content)>LIMITS['bytes']+ENVELOPE_ALLOWANCE:
                    raise error(ServingError('SCREEN_LIMIT_EXCEEDED'))
            request._body=bytes(content)
            try:
                value=json.loads(content,object_pairs_hook=unique_object,
                    parse_constant=lambda value: (_ for _ in ()).throw(ValueError('nonfinite JSON')))
                if not isinstance(value,dict) or 'screen' not in value:
                    raise ValueError('invalid body')
                validate(value['screen'])
            except ServingError as exc:
                raise error(exc) from exc
            except (ValueError,UnicodeError,RecursionError) as exc:
                raise error(ServingError('INVALID_SCREEN')) from exc
            request.state.screen=value['screen']
            try:
                return await original(request)
            except RequestValidationError as exc:
                raise error(ServingError('INVALID_SCREEN')) from exc
        return bounded


router=APIRouter(prefix='/api/v2/screening',tags=['fixture-screening'],route_class=BoundedRoute)


@router.post('/evaluate',response_model=ScreeningEnvelope,
    responses={code:{'model':ScreeningError} for code in (403,404,422,503)})
def screening_evaluate(body: EvaluationRequest, request: Request):
    try:
        store=configured_store()
        result=evaluate(store,body.scan_run_id,body.manifest_sha256,request.state.screen)
        # Fixture-mode revocation is also fail-closed if configuration changes mid-evaluation.
        configured_store()
        return result
    except ServingError as exc:
        raise error(exc) from exc
