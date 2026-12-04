import hmac

from fastapi import HTTPException, Request


def get_token(request: Request) -> str | None:
    return request.headers.get("X-AssetFinder-Token") or request.query_params.get("token")


def is_authorized(expected: str, provided: str | None) -> bool:
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected, provided)


def require_token(request: Request) -> None:
    expected = request.app.state.settings.token
    if not is_authorized(expected, get_token(request)):
        raise HTTPException(status_code=401, detail={"code": "unauthorized", "message": "缺少或错误的访问令牌"})