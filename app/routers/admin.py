from __future__ import annotations

import re
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.config import settings
from app.database import get_db
from app.models import Banner, Category, Product, User
from app.schemas import (
    AdminAppSettingsIn,
    AdminAppSettingsOut,
    AdminBannerIn,
    AdminBannerOut,
    AdminBootstrapOut,
    AdminCategoryIn,
    AdminCategoryOut,
    AdminLoginIn,
    AdminProgramsSettingsIn,
    AdminProgramsSettingsOut,
    AdminProductIn,
    AdminProductOut,
    AdminUploadOut,
)
from app.services.app_settings import APP_SETTINGS_FIELDS, get_app_settings, get_or_create_app_settings
from app.services.loyalty import (
    get_bonus_earn_percent,
    get_loyalty_category_slug,
    get_loyalty_category_slugs,
    get_loyalty_goal,
    get_loyalty_settings,
    get_or_create_loyalty_settings,
    is_bonus_enabled,
    is_bonus_redemption_enabled,
    normalize_loyalty_category_slugs,
    serialize_loyalty_category_slugs,
)
from app.services.menu import (
    minimum_size_price_cents,
    normalize_addon_options,
    normalize_size_options,
    parse_addon_options,
    resolve_size_options,
    serialize_option_payloads,
    supports_addons,
    supports_sizes,
)
from app.services.session_auth import sign_role_session_token, verify_role_session_token, verify_session_token

router = APIRouter(tags=["admin"])

BASE_DIR = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
UPLOADS_DIR = BASE_DIR / "static" / "uploads"

ADMIN_COOKIE_NAME = "bloom_admin_session"
ADMIN_ROLE = "florist_admin"
MAX_IMAGE_UPLOAD_SIZE_BYTES = 5 * 1024 * 1024
ALLOWED_IMAGE_EXTENSIONS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".gif": "image/gif",
}


def _admin_session_secret() -> str:
    return f"{settings.SESSION_SECRET}:{settings.STAFF_SECRET}:admin"


def _should_secure_cookie(request: Request) -> bool:
    forwarded_proto = request.headers.get("X-Forwarded-Proto", "").split(",", 1)[0].strip().lower()
    if forwarded_proto:
        return forwarded_proto == "https"
    if request.url.hostname in {"localhost", "127.0.0.1"}:
        return False
    return settings.PUBLIC_BASE_URL.startswith("https://")


def _trimmed(value: str | None) -> str | None:
    normalized = (value or "").strip()
    return normalized or None


def _normalize_category_slug(value: str) -> str:
    slug = value.strip().lower().replace("_", "-")
    slug = re.sub(r"\s+", "-", slug)
    slug = re.sub(r"[^\w-]+", "", slug)
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    if not slug:
        raise HTTPException(status_code=400, detail="Укажите корректный slug категории.")
    if len(slug) > 80:
        raise HTTPException(status_code=400, detail="Slug категории не должен быть длиннее 80 символов.")
    return slug


def _normalize_category_name(value: str) -> str:
    name = _trimmed(value)
    if not name:
        raise HTTPException(status_code=400, detail="Укажите название категории.")
    if len(name) > 120:
        raise HTTPException(status_code=400, detail="Название категории не должно быть длиннее 120 символов.")
    return name


def _normalize_banner_payload(payload: AdminBannerIn) -> dict:
    title = _trimmed(payload.title)
    if not title:
        raise HTTPException(status_code=400, detail="Укажите заголовок баннера.")

    return {
        "title": title,
        "subtitle": _trimmed(payload.subtitle),
        "description": _trimmed(payload.description),
        "image_url": _trimmed(payload.image_url),
        "cta_label": _trimmed(payload.cta_label),
        "sort_order": payload.sort_order,
        "is_active": payload.is_active,
    }


def _normalize_product_payload(payload: AdminProductIn) -> dict:
    product_type = _trimmed(payload.product_type)
    if not product_type:
        raise HTTPException(status_code=400, detail="Укажите тип продукции.")

    name = _trimmed(payload.name)
    if not name:
        raise HTTPException(status_code=400, detail="Укажите название товара.")

    size_options = normalize_size_options([item.model_dump() for item in payload.size_options])
    addon_options = normalize_addon_options([item.model_dump() for item in payload.addon_options])
    if not size_options:
        raise HTTPException(status_code=400, detail="Добавьте хотя бы один формат с ценой.")

    min_price_cents = minimum_size_price_cents(
        resolve_size_options(size_options, product_type=product_type, base_price_cents=0),
        fallback=0,
    )

    return {
        "category_id": payload.category_id,
        "product_type": product_type,
        "name": name,
        "description": _trimmed(payload.description),
        "composition": _trimmed(payload.composition),
        "image_url": _trimmed(payload.image_url),
        "badge": _trimmed(payload.badge),
        "volume_ml": None,
        "weight_g": None,
        "calories_kcal": payload.calories_kcal,
        "price_cents": min_price_cents,
        "sort_order": payload.sort_order,
        "has_sizes": supports_sizes(resolve_size_options(size_options, product_type=product_type, base_price_cents=0)),
        "has_addons": supports_addons(parse_addon_options(addon_options)),
        "size_options_json": serialize_option_payloads(size_options),
        "addon_options_json": serialize_option_payloads(addon_options),
        "is_active": payload.is_active,
    }


def _serialize_product(product: Product) -> AdminProductOut:
    category_slug = product.category.slug if product.category else None
    category_name = product.category.name if product.category else None
    size_options = resolve_size_options(
        product.size_options_json,
        product_type=product.product_type,
        base_price_cents=product.price_cents,
    )
    addon_options = parse_addon_options(product.addon_options_json)
    return AdminProductOut(
        id=product.id,
        category_id=product.category_id,
        category_slug=category_slug,
        category_name=category_name,
        product_type=product.product_type,
        name=product.name,
        description=product.description,
        composition=product.composition,
        image_url=product.image_url,
        badge=product.badge,
        calories_kcal=product.calories_kcal,
        price_cents=minimum_size_price_cents(size_options, fallback=product.price_cents),
        sort_order=product.sort_order,
        has_sizes=supports_sizes(size_options),
        has_addons=supports_addons(addon_options),
        is_active=product.is_active,
        size_options=size_options,
        addon_options=addon_options,
    )


def _serialize_banner(banner: Banner) -> AdminBannerOut:
    return AdminBannerOut.model_validate(banner)


def _serialize_program_settings(loyalty_settings) -> AdminProgramsSettingsOut:
    loyalty_category_slugs = get_loyalty_category_slugs(loyalty_settings)
    return AdminProgramsSettingsOut(
        classic_category_slug=loyalty_category_slugs[0],
        classic_category_slugs=loyalty_category_slugs,
        paid_items_per_reward=get_loyalty_goal(loyalty_settings),
        bonus_enabled=is_bonus_enabled(loyalty_settings),
        bonus_earn_percent=get_bonus_earn_percent(loyalty_settings),
        bonus_redeem_enabled=is_bonus_redemption_enabled(loyalty_settings),
    )


def _serialize_app_settings(app_settings) -> AdminAppSettingsOut:
    return AdminAppSettingsOut(
        **{
            field_name: str(getattr(app_settings, field_name, "") or "")
            for field_name in APP_SETTINGS_FIELDS
        }
    )


async def _normalize_program_settings_payload(
    payload: AdminProgramsSettingsIn,
    db: AsyncSession,
) -> dict[str, int | str | bool]:
    requested_category_slugs = payload.classic_category_slugs or [payload.classic_category_slug or ""]
    classic_category_slugs = normalize_loyalty_category_slugs(requested_category_slugs)
    if not classic_category_slugs:
        raise HTTPException(status_code=400, detail="Укажите категорию для программы лояльности.")

    existing_category_slugs = set(
        (
            await db.execute(
                select(Category.slug).where(Category.slug.in_(classic_category_slugs))
            )
        ).scalars().all()
    )
    missing_category_slugs = [slug for slug in classic_category_slugs if slug not in existing_category_slugs]
    if missing_category_slugs:
        missing_label = ", ".join(missing_category_slugs)
        raise HTTPException(
            status_code=404,
            detail=f"Категории для программы лояльности не найдены: {missing_label}.",
        )

    return {
        "classic_category_slug": classic_category_slugs[0],
        "classic_category_slugs": serialize_loyalty_category_slugs(classic_category_slugs),
        "paid_items_per_reward": payload.paid_items_per_reward,
        "bonus_enabled": payload.bonus_enabled,
        "bonus_earn_percent": payload.bonus_earn_percent,
        "bonus_redeem_enabled": payload.bonus_redeem_enabled,
    }


def _resolve_upload_extension(filename: str | None, content_type: str | None) -> str:
    suffix = Path(filename or "").suffix.lower()
    if suffix in ALLOWED_IMAGE_EXTENSIONS:
        return suffix

    normalized_content_type = (content_type or "").lower().strip()
    for extension, allowed_content_type in ALLOWED_IMAGE_EXTENSIONS.items():
        if normalized_content_type == allowed_content_type:
            return extension

    raise HTTPException(
        status_code=400,
        detail="Поддерживаются только PNG, JPG, WEBP, SVG и GIF.",
    )


async def _get_barista_from_customer_session(request: Request, db: AsyncSession) -> User | None:
    token = request.cookies.get("bloom_session") or request.cookies.get("coffee_session", "")
    payload = verify_session_token(token=token, secret=settings.SESSION_SECRET)
    if payload is None:
        return None

    result = await db.execute(
        select(User).where(
            User.telegram_id == int(payload["tg"]),
            User.is_barista.is_(True),
        )
    )
    return result.scalar_one_or_none()


async def require_admin(request: Request, db: AsyncSession = Depends(get_db)) -> User | None:
    barista_user = await _get_barista_from_customer_session(request=request, db=db)
    if barista_user is not None:
        return barista_user

    token = request.cookies.get(ADMIN_COOKIE_NAME, "")
    if verify_role_session_token(token=token, secret=_admin_session_secret(), expected_role=ADMIN_ROLE) is None:
        raise HTTPException(status_code=401, detail="Требуется вход флориста.")
    return None


async def _get_category_or_none(category_id: int | None, db: AsyncSession) -> Category | None:
    if category_id is None:
        return None
    category = await db.get(Category, category_id)
    if category is None:
        raise HTTPException(status_code=404, detail="Категория не найдена.")
    return category


async def _get_banner_or_404(banner_id: int, db: AsyncSession) -> Banner:
    banner = await db.get(Banner, banner_id)
    if banner is None:
        raise HTTPException(status_code=404, detail="Баннер не найден.")
    return banner


async def _get_product_or_404(product_id: int, db: AsyncSession) -> Product:
    result = await db.execute(
        select(Product)
        .options(joinedload(Product.category))
        .where(Product.id == product_id)
    )
    product = result.scalar_one_or_none()
    if product is None:
        raise HTTPException(status_code=404, detail="Товар не найден.")
    return product


@router.get("/admin", response_class=HTMLResponse)
async def admin_panel(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={},
    )


@router.post("/api/admin/login")
async def admin_login(payload: AdminLoginIn, request: Request, response: Response) -> dict[str, bool]:
    if payload.secret.strip() != settings.STAFF_SECRET:
        raise HTTPException(status_code=401, detail="Неверный секрет флориста.")

    token = sign_role_session_token(
        role=ADMIN_ROLE,
        secret=_admin_session_secret(),
        ttl_seconds=settings.SESSION_TTL_SECONDS,
    )
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=token,
        max_age=settings.SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=_should_secure_cookie(request),
        path="/",
    )
    return {"ok": True}


@router.post("/api/admin/logout")
async def admin_logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(key=ADMIN_COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/api/admin/bootstrap", response_model=AdminBootstrapOut)
async def admin_bootstrap(
    _: User | None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminBootstrapOut:
    program_settings = await get_loyalty_settings(db)
    app_settings = await get_app_settings(db)
    banners = (
        await db.execute(
            select(Banner).order_by(Banner.sort_order.asc(), Banner.id.asc())
        )
    ).scalars().all()
    categories = (
        await db.execute(
            select(Category).order_by(Category.sort_order.asc(), Category.id.asc())
        )
    ).scalars().all()
    products = (
        await db.execute(
            select(Product)
            .options(joinedload(Product.category))
            .order_by(Product.category_id.asc().nulls_last(), Product.sort_order.asc(), Product.id.asc())
        )
    ).scalars().all()

    return AdminBootstrapOut(
        banners=[_serialize_banner(banner) for banner in banners],
        categories=[AdminCategoryOut.model_validate(category) for category in categories],
        products=[_serialize_product(product) for product in products],
        program_settings=_serialize_program_settings(program_settings),
        app_settings=_serialize_app_settings(app_settings),
    )


@router.put("/api/admin/program-settings", response_model=AdminProgramsSettingsOut)
@router.put("/api/admin/loyalty-settings", response_model=AdminProgramsSettingsOut)
async def update_program_settings(
    payload: AdminProgramsSettingsIn,
    _: User | None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminProgramsSettingsOut:
    loyalty_settings = await get_or_create_loyalty_settings(db)
    normalized = await _normalize_program_settings_payload(payload, db)

    loyalty_settings.classic_category_slug = normalized["classic_category_slug"]
    loyalty_settings.classic_category_slugs = normalized["classic_category_slugs"]
    loyalty_settings.paid_items_per_reward = normalized["paid_items_per_reward"]
    loyalty_settings.bonus_enabled = normalized["bonus_enabled"]
    loyalty_settings.bonus_earn_percent = normalized["bonus_earn_percent"]
    loyalty_settings.bonus_redeem_enabled = normalized["bonus_redeem_enabled"]

    await db.commit()
    await db.refresh(loyalty_settings)
    return _serialize_program_settings(loyalty_settings)


@router.put("/api/admin/app-settings", response_model=AdminAppSettingsOut)
async def update_app_settings(
    payload: AdminAppSettingsIn,
    _: User | None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminAppSettingsOut:
    app_settings = await get_or_create_app_settings(db)
    for field_name, value in payload.model_dump().items():
        setattr(app_settings, field_name, value)

    await db.commit()
    await db.refresh(app_settings)
    return _serialize_app_settings(app_settings)


@router.post(
    "/api/admin/banners",
    response_model=AdminBannerOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_banner(
    payload: AdminBannerIn,
    _: User | None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminBannerOut:
    banner = Banner(**_normalize_banner_payload(payload))
    db.add(banner)
    await db.commit()
    await db.refresh(banner)
    return _serialize_banner(banner)


@router.put("/api/admin/banners/{banner_id}", response_model=AdminBannerOut)
async def update_banner(
    banner_id: int,
    payload: AdminBannerIn,
    _: User | None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminBannerOut:
    banner = await _get_banner_or_404(banner_id, db)
    normalized = _normalize_banner_payload(payload)

    for key, value in normalized.items():
        setattr(banner, key, value)

    await db.commit()
    await db.refresh(banner)
    return _serialize_banner(banner)


@router.post(
    "/api/admin/categories",
    response_model=AdminCategoryOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_category(
    payload: AdminCategoryIn,
    _: User | None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminCategoryOut:
    slug = _normalize_category_slug(payload.slug)
    name = _normalize_category_name(payload.name)
    existing = await db.scalar(select(Category).where(Category.slug == slug))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Категория с таким slug уже существует.")

    category = Category(
        slug=slug,
        name=name,
        sort_order=payload.sort_order,
        is_active=payload.is_active,
    )
    db.add(category)
    await db.commit()
    await db.refresh(category)
    return AdminCategoryOut.model_validate(category)


@router.put("/api/admin/categories/{category_id}", response_model=AdminCategoryOut)
async def update_category(
    category_id: int,
    payload: AdminCategoryIn,
    _: User | None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminCategoryOut:
    category = await db.get(Category, category_id)
    if category is None:
        raise HTTPException(status_code=404, detail="Категория не найдена.")

    slug = _normalize_category_slug(payload.slug)
    name = _normalize_category_name(payload.name)
    existing = await db.scalar(select(Category).where(Category.slug == slug, Category.id != category_id))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Категория с таким slug уже существует.")

    category.slug = slug
    category.name = name
    category.sort_order = payload.sort_order
    category.is_active = payload.is_active
    await db.commit()
    await db.refresh(category)
    return AdminCategoryOut.model_validate(category)


@router.post(
    "/api/admin/products",
    response_model=AdminProductOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_product(
    payload: AdminProductIn,
    _: User | None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminProductOut:
    normalized = _normalize_product_payload(payload)
    await _get_category_or_none(normalized["category_id"], db)

    product = Product(**normalized)
    db.add(product)
    await db.commit()
    product = await _get_product_or_404(product.id, db)
    return _serialize_product(product)


@router.put("/api/admin/products/{product_id}", response_model=AdminProductOut)
async def update_product(
    product_id: int,
    payload: AdminProductIn,
    _: User | None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminProductOut:
    product = await _get_product_or_404(product_id, db)
    normalized = _normalize_product_payload(payload)
    await _get_category_or_none(normalized["category_id"], db)

    for key, value in normalized.items():
        setattr(product, key, value)

    await db.commit()
    product = await _get_product_or_404(product_id, db)
    return _serialize_product(product)


@router.post("/api/admin/uploads/images", response_model=AdminUploadOut)
async def upload_image(
    file: UploadFile = File(...),
    _: User | None = Depends(require_admin),
) -> AdminUploadOut:
    extension = _resolve_upload_extension(file.filename, file.content_type)

    try:
        content = await file.read()
    finally:
        await file.close()

    if not content:
        raise HTTPException(status_code=400, detail="Файл пустой.")
    if len(content) > MAX_IMAGE_UPLOAD_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="Изображение не должно быть больше 5 МБ.")

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid4().hex}{extension}"
    target_path = UPLOADS_DIR / filename
    target_path.write_bytes(content)

    return AdminUploadOut(url=f"/static/uploads/{filename}")
