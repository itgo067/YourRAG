"""Authentication and activity routes."""

from fastapi import APIRouter, HTTPException, Query, Depends, Response, Request
from fastapi.responses import RedirectResponse
from urllib.parse import urlencode

from schemas import (
    UserResponse,
    ActivitiesResponse,
    UserStatsResponse,
)
from auth import (
    get_github_user,
    get_gitee_user,
    get_lazycat_oidc_user,
    create_access_token,
    get_current_user,
    prisma,
)
from activity_service import (
    ActivityService,
    record_login,
)
from config_service import ConfigService
import config

router = APIRouter()

# GitHub OAuth callback URL
GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
# Gitee OAuth callback URL
GITEE_AUTHORIZE_URL = "https://gitee.com/oauth/authorize"


def oidc_enabled() -> bool:
    return bool(
        config.LAZYCAT_AUTH_OIDC_CLIENT_ID
        and config.LAZYCAT_AUTH_OIDC_CLIENT_SECRET
        and config.LAZYCAT_AUTH_OIDC_AUTH_URI
        and config.LAZYCAT_AUTH_OIDC_TOKEN_URI
        and config.LAZYCAT_AUTH_OIDC_USERINFO_URI
    )


def build_external_redirect_uri(request: Request, callback_path: str) -> str:
    forwarded_host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    forwarded_proto = request.headers.get("x-forwarded-proto", "https")
    return f"{forwarded_proto}://{forwarded_host}{callback_path}"


def redirect_with_frontend_error(error: str, reason: str | None = None):
    params = {"error": error}
    if reason:
        params["reason"] = reason
    return RedirectResponse(url=f"{config.FRONTEND_URL}?{urlencode(params)}", status_code=302)


# =====================
# Auth Routes
# =====================


@router.get("/auth/providers")
async def get_auth_providers():
    """Get available authentication providers."""
    providers = []
    if config.GITHUB_CLIENT_ID and config.GITHUB_CLIENT_SECRET:
        providers.append("github")
    if config.GITEE_CLIENT_ID and config.GITEE_CLIENT_SECRET:
        providers.append("gitee")
    if oidc_enabled():
        providers.append("oidc")
    return {"providers": providers}


@router.get("/auth/github")
async def github_login(request: Request):
    """Redirect to GitHub OAuth login."""
    callback_url = str(request.url_for("github_callback"))
    redirect_uri = f"{GITHUB_AUTHORIZE_URL}?client_id={config.GITHUB_CLIENT_ID}&scope=user:email&redirect_uri={callback_url}"
    return RedirectResponse(url=redirect_uri)


@router.get("/auth/github/callback")
async def github_callback(code: str, request: Request, response: Response):
    """Handle GitHub OAuth callback."""
    try:
        callback_url = str(request.url_for("github_callback"))
        github_user = await get_github_user(code, callback_url)

        # Find or create user
        user = await prisma.user.find_unique(where={"githubId": str(github_user["id"])})

        if not user:
            # Check if registration is disabled (except for first user who becomes admin)
            user_count = await prisma.user.count()
            
            if user_count > 0:
                # Check if registration is disabled
                config_service = ConfigService()
                if config_service.is_registration_disabled():
                    from urllib.parse import urlencode
                    error_params = urlencode({
                        "error": "registration_disabled",
                        "reason": "New user registration is currently disabled"
                    })
                    return RedirectResponse(
                        url=f"{config.FRONTEND_URL}?{error_params}", status_code=302
                    )
            
            role = "ADMIN" if user_count == 0 else "USER"

            user = await prisma.user.create(
                data={
                    "githubId": str(github_user["id"]),
                    "username": github_user["login"],
                    "email": github_user.get("email"),
                    "avatarUrl": github_user.get("avatar_url"),
                    "role": role,
                }
            )

        # Check if user is banned - prevent login for banned users
        if user.banned:
            from urllib.parse import urlencode
            error_params = urlencode({
                "error": "banned",
                "reason": user.banReason or "Your account has been banned"
            })
            return RedirectResponse(
                url=f"{config.FRONTEND_URL}?{error_params}", status_code=302
            )

        # Create JWT token
        token = create_access_token(data={"sub": str(user.id)})

        # Record login activity
        await record_login(prisma, user.id, provider="GitHub")

        # Set cookie and redirect to frontend
        response = RedirectResponse(url=config.FRONTEND_URL, status_code=302)
        response.set_cookie(
            key="token",
            value=token,
            httponly=True,
            secure=False,  # Set to True in production with HTTPS
            samesite="lax",
            max_age=60 * 60 * 24 * 7,  # 7 days
        )

        return response

    except Exception as e:
        import traceback

        error_msg = str(e) if str(e) else "Login failed"
        print(f"OAuth callback error: {error_msg}")
        print(traceback.format_exc())
        # Redirect to frontend with error parameter
        from urllib.parse import urlencode

        error_params = urlencode({"error": error_msg})
        return RedirectResponse(
            url=f"{config.FRONTEND_URL}?{error_params}", status_code=302
        )


@router.get("/auth/gitee")
async def gitee_login(request: Request):
    """Redirect to Gitee OAuth login."""
    callback_url = str(request.url_for("gitee_callback"))
    redirect_uri = f"{GITEE_AUTHORIZE_URL}?client_id={config.GITEE_CLIENT_ID}&response_type=code&redirect_uri={callback_url}"
    return RedirectResponse(url=redirect_uri)


@router.get("/auth/gitee/callback")
async def gitee_callback(code: str, request: Request, response: Response):
    """Handle Gitee OAuth callback."""
    try:
        callback_url = str(request.url_for("gitee_callback"))
        gitee_user = await get_gitee_user(code, callback_url)

        # Find or create user
        user = await prisma.user.find_unique(where={"giteeId": str(gitee_user["id"])})

        if not user:
            # Check if registration is disabled (except for first user who becomes admin)
            user_count = await prisma.user.count()
            
            if user_count > 0:
                # Check if registration is disabled
                config_service = ConfigService()
                if config_service.is_registration_disabled():
                    from urllib.parse import urlencode
                    error_params = urlencode({
                        "error": "registration_disabled",
                        "reason": "New user registration is currently disabled"
                    })
                    return RedirectResponse(
                        url=f"{config.FRONTEND_URL}?{error_params}", status_code=302
                    )
            
            role = "ADMIN" if user_count == 0 else "USER"

            user = await prisma.user.create(
                data={
                    "giteeId": str(gitee_user["id"]),
                    "username": gitee_user["login"],
                    "email": gitee_user.get("email"),
                    "avatarUrl": gitee_user.get("avatar_url"),
                    "role": role,
                }
            )

        # Check if user is banned - prevent login for banned users
        if user.banned:
            from urllib.parse import urlencode
            error_params = urlencode({
                "error": "banned",
                "reason": user.banReason or "Your account has been banned"
            })
            return RedirectResponse(
                url=f"{config.FRONTEND_URL}?{error_params}", status_code=302
            )

        # Create JWT token
        token = create_access_token(data={"sub": str(user.id)})

        # Record login activity
        await record_login(prisma, user.id, provider="Gitee")

        # Set cookie and redirect to frontend
        response = RedirectResponse(url=config.FRONTEND_URL, status_code=302)
        response.set_cookie(
            key="token",
            value=token,
            httponly=True,
            secure=False,  # Set to True in production with HTTPS
            samesite="lax",
            max_age=60 * 60 * 24 * 7,  # 7 days
        )

        return response

    except Exception as e:
        import traceback

        error_msg = str(e) if str(e) else "Login failed"
        print(f"OAuth callback error: {error_msg}")
        print(traceback.format_exc())
        # Redirect to frontend with error parameter
        from urllib.parse import urlencode

        error_params = urlencode({"error": error_msg})
        return RedirectResponse(
            url=f"{config.FRONTEND_URL}?{error_params}", status_code=302
        )


@router.get("/auth/oidc/config")
async def oidc_config():
    """Get Lazycat OIDC configuration."""
    return {
        "enabled": oidc_enabled(),
        "auth_uri": config.LAZYCAT_AUTH_OIDC_AUTH_URI if oidc_enabled() else None,
        "client_id": config.LAZYCAT_AUTH_OIDC_CLIENT_ID if oidc_enabled() else None,
    }


@router.get("/auth/oidc")
async def oidc_login(request: Request):
    """Redirect to Lazycat OIDC login."""
    if not oidc_enabled():
        raise HTTPException(status_code=404, detail="OIDC login is not configured")

    callback_url = build_external_redirect_uri(request, "/auth/oidc/callback")
    params = urlencode(
        {
            "response_type": "code",
            "client_id": config.LAZYCAT_AUTH_OIDC_CLIENT_ID,
            "redirect_uri": callback_url,
            "scope": "openid email profile groups",
        }
    )
    return RedirectResponse(
        url=f"{config.LAZYCAT_AUTH_OIDC_AUTH_URI}?{params}",
        status_code=302,
    )


@router.get("/auth/oidc/callback")
async def oidc_callback(request: Request, code: str = "", error: str = ""):
    """Handle Lazycat OIDC callback."""
    try:
        if error:
            return redirect_with_frontend_error("oidc_error", error)
        if not code:
            return redirect_with_frontend_error("oidc_error", "Missing authorization code")

        callback_url = build_external_redirect_uri(request, "/auth/oidc/callback")
        oidc_user = await get_lazycat_oidc_user(code, callback_url)

        oidc_sub = str(
            oidc_user.get("sub")
            or oidc_user.get("preferred_username")
            or oidc_user.get("name")
            or ""
        ).strip()
        if not oidc_sub:
            raise ValueError("Cannot identify user from OIDC userinfo")

        email = str(oidc_user.get("email") or f"{oidc_sub}@lazycat.local")
        username = str(
            oidc_user.get("preferred_username")
            or oidc_user.get("name")
            or oidc_sub
        )
        avatar_url = oidc_user.get("picture") or oidc_user.get("avatar_url")

        user = await prisma.user.find_first(where={"email": email})

        if not user:
            user_count = await prisma.user.count()
            if user_count > 0:
                config_service = ConfigService()
                if config_service.is_registration_disabled():
                    return redirect_with_frontend_error(
                        "registration_disabled",
                        "New user registration is currently disabled",
                    )

            role = "ADMIN" if user_count == 0 else "USER"
            user = await prisma.user.create(
                data={
                    "username": username,
                    "email": email,
                    "avatarUrl": avatar_url,
                    "role": role,
                }
            )

        if user.banned:
            return redirect_with_frontend_error(
                "banned",
                user.banReason or "Your account has been banned",
            )

        token = create_access_token(data={"sub": str(user.id)})
        await record_login(prisma, user.id, provider="Lazycat")

        response = RedirectResponse(url=config.FRONTEND_URL, status_code=302)
        response.set_cookie(
            key="token",
            value=token,
            httponly=True,
            secure=False,
            samesite="lax",
            max_age=60 * 60 * 24 * 7,
        )
        return response
    except Exception as e:
        import traceback

        error_msg = str(e) if str(e) else "OIDC login failed"
        print(f"OIDC callback error: {error_msg}")
        print(traceback.format_exc())
        return redirect_with_frontend_error("oidc_error", error_msg)


@router.get("/auth/me", response_model=UserResponse)
async def get_me(current_user=Depends(get_current_user)):
    """Get current authenticated user."""
    return UserResponse(
        id=current_user.id,
        githubId=current_user.githubId,
        giteeId=current_user.giteeId,
        username=current_user.username,
        email=current_user.email,
        avatarUrl=current_user.avatarUrl,
        role=current_user.role,
        topK=current_user.topK,
        similarityThreshold=current_user.similarityThreshold,
        credits=current_user.credits,
    )


@router.post("/auth/logout")
async def logout(response: Response):
    """Logout and clear cookie."""
    response = Response(
        content='{"message": "Logged out"}', media_type="application/json"
    )
    response.delete_cookie(key="token")
    return response


# =====================
# Activity Routes
# =====================


@router.get("/activities", response_model=ActivitiesResponse)
async def get_activities(
    limit: int = Query(10, ge=1, le=50, description="Number of activities to return"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    current_user=Depends(get_current_user),
):
    """Get current user's activities."""
    try:
        service = ActivityService(prisma)
        activities = await service.get_user_activities(
            user_id=current_user.id, limit=limit, offset=offset
        )
        total = await service.get_activity_count(current_user.id)

        return ActivitiesResponse(activities=activities, total=total)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/activities")
async def clear_activities(current_user=Depends(get_current_user)):
    """Clear all activities for the current user."""
    try:
        service = ActivityService(prisma)
        count = await service.clear_user_activities(current_user.id)
        return {"message": f"Successfully cleared {count} activities"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/user/stats", response_model=UserStatsResponse)
async def get_user_stats(current_user=Depends(get_current_user)):
    """Get current user's statistics."""
    try:
        service = ActivityService(prisma)
        stats = await service.get_user_stats(current_user.id)
        return UserStatsResponse(**stats)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
