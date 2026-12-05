import hmac

from fastapi import HTTPException, Request


def get_token(request: Request) -> str | None:
    header = request.headers.get("X-AssetFinder-Token")
    if header:
        return header
    query = request.query_params.get("token")
    if query:
        return query
    parts = request.url.path.split("/")
    if len(parts) > 6 and parts[1] == "api" and parts[2] == "assets" and parts[4] == "spine":
        return parts[5]
    return None


def is_authorized(expected: str, provided: str | None) -> bool:
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected, provided)


def require_token(request: Request) -> None:
    expected = request.app.state.settings.token
    if not is_authorized(expected, get_token(request)):
        raise HTTPException(status_code=401, detail={"code": "unauthorized", "message": "缺少或错误的访问令牌"})