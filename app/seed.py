from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Banner, Branch, Category, Product, PromoCode, PromoDiscountType
from app.services.menu import default_addon_option_payloads, default_size_option_payloads, serialize_option_payloads, supports_addons, supports_sizes

BRANCHES = [
    {
        "city": "Минск",
        "name": "Bloom Flow Немига",
        "address": "ул. Немига, 12",
        "phone": "+375291110011",
        "hours_text": "Ежедневно 09:00-21:00",
        "image_url": "/static/images/branch-nemiga.svg",
        "pickup_available": True,
        "delivery_available": True,
        "sort_order": 10,
    },
    {
        "city": "Минск",
        "name": "Bloom Flow Dana Mall",
        "address": "ул. Петра Мстиславца, 11",
        "phone": "+375291110022",
        "hours_text": "Ежедневно 10:00-22:00",
        "image_url": "/static/images/branch-vostok.svg",
        "pickup_available": True,
        "delivery_available": True,
        "sort_order": 20,
    },
    {
        "city": "Гродно",
        "name": "Bloom Flow Центр",
        "address": "ул. Советская, 18",
        "phone": "+375291110033",
        "hours_text": "Ежедневно 09:00-20:00",
        "image_url": "/static/images/branch-grodno.svg",
        "pickup_available": True,
        "delivery_available": True,
        "sort_order": 30,
    },
]

CATEGORIES = [
    {"slug": "mono", "name": "Монобукеты", "sort_order": 10},
    {"slug": "seasonal", "name": "Сезонные композиции", "sort_order": 20},
    {"slug": "plants", "name": "Комнатные растения", "sort_order": 30},
    {"slug": "gifts", "name": "Открытки и декор", "sort_order": 40},
]

BANNERS = [
    {
        "title": "Букет дня",
        "subtitle": "-15% по промокоду BLOOM15",
        "description": "Соберите свежий букет к нужному времени и заберите его без ожидания.",
        "image_url": "/static/images/banner-day.svg",
        "cta_label": "Выбрать букет",
        "sort_order": 10,
    },
    {
        "title": "Свадебная коллекция",
        "subtitle": "Белые и зеленые композиции",
        "description": "Нежные букеты для церемонии, росписи и подарка в важный день.",
        "image_url": "/static/images/banner-wedding.svg",
        "cta_label": "Собрать заказ",
        "sort_order": 20,
    },
]

PRODUCTS = [
    {
        "category_slug": "mono",
        "name": "Монобукет из белых тюльпанов",
        "description": "Свежие тюльпаны в минималистичной упаковке.",
        "price_cents": 3900,
        "image_url": "/static/images/bouquet-tulips.svg",
        "badge": "Хит",
    },
    {
        "category_slug": "mono",
        "name": "Монобукет из кустовых роз",
        "description": "Нежные розы с воздушной зеленью и лентой.",
        "price_cents": 5200,
        "image_url": "/static/images/bouquet-roses.svg",
        "badge": None,
    },
    {
        "category_slug": "mono",
        "name": "Монобукет из ранункулюсов",
        "description": "Фактурные лепестки и мягкая бело-зеленая палитра.",
        "price_cents": 6400,
        "image_url": "/static/images/bouquet-ranunculus.svg",
        "badge": "Популярно",
    },
    {
        "category_slug": "seasonal",
        "name": "Лесная композиция",
        "description": "Эвкалипт, хризантема и белые акценты в глубокой зелени.",
        "price_cents": 6900,
        "image_url": "/static/images/bouquet-forest.svg",
        "badge": "Сезон",
    },
    {
        "category_slug": "seasonal",
        "name": "Белая классика",
        "description": "Розы, эустома и матовая упаковка в салонном стиле.",
        "price_cents": 7800,
        "image_url": "/static/images/bouquet-white.svg",
        "badge": "Премиум",
    },
    {
        "category_slug": "seasonal",
        "name": "Нежность в коробке",
        "description": "Композиция в шляпной коробке для подарка без вазы.",
        "price_cents": 8600,
        "image_url": "/static/images/bouquet-box.svg",
        "badge": "Подарок",
    },
    {
        "category_slug": "plants",
        "name": "Орхидея фаленопсис",
        "description": "Живая орхидея в лаконичном кашпо для дома или офиса.",
        "price_cents": 5900,
        "image_url": "/static/images/plant-orchid.svg",
        "badge": None,
    },
    {
        "category_slug": "plants",
        "name": "Олива в кашпо",
        "description": "Средиземноморский акцент для светлого интерьера.",
        "price_cents": 7400,
        "image_url": "/static/images/plant-olive.svg",
        "badge": "Интерьер",
    },
    {
        "category_slug": "plants",
        "name": "Эвкалипт в кашпо",
        "description": "Ароматная зелень и графичный силуэт для современной витрины.",
        "price_cents": 4800,
        "image_url": "/static/images/plant-eucalyptus.svg",
        "badge": None,
    },
    {
        "category_slug": "gifts",
        "name": "Стеклянная ваза",
        "description": "Прозрачная цилиндрическая ваза для букетов среднего размера.",
        "price_cents": 1900,
        "image_url": "/static/images/gift-vase.svg",
        "badge": None,
    },
    {
        "category_slug": "gifts",
        "name": "Открытка ручной работы",
        "description": "Минималистичная карточка для короткого пожелания.",
        "price_cents": 600,
        "image_url": "/static/images/gift-card.svg",
        "badge": None,
    },
    {
        "category_slug": "gifts",
        "name": "Аромасвеча Cedar Bloom",
        "description": "Теплый древесный аромат для подарочного набора.",
        "price_cents": 2400,
        "image_url": "/static/images/gift-candle.svg",
        "badge": "Дополнение",
    },
]


async def seed_data(session: AsyncSession) -> None:
    branch_exists = await session.scalar(select(Branch.id).limit(1))
    if branch_exists is None:
        session.add_all(Branch(**item) for item in BRANCHES)

    category_exists = await session.scalar(select(Category.id).limit(1))
    if category_exists is None:
        session.add_all(Category(**item) for item in CATEGORIES)

    await session.flush()

    category_result = await session.execute(select(Category))
    category_map = {category.slug: category for category in category_result.scalars().all()}

    banner_exists = await session.scalar(select(Banner.id).limit(1))
    if banner_exists is None:
        session.add_all(Banner(**item) for item in BANNERS)

    product_exists = await session.scalar(select(Product.id).limit(1))
    if product_exists is None:
        for index, item in enumerate(PRODUCTS, start=1):
            category_slug = item["category_slug"]
            category = category_map[category_slug]
            has_floral_addons = category_slug in {"mono", "seasonal"}
            session.add(
                Product(
                    category_id=category.id,
                    product_type=category_slug,
                    name=item["name"],
                    description=item["description"],
                    composition=item.get("composition"),
                    price_cents=item["price_cents"],
                    image_url=item["image_url"],
                    badge=item["badge"],
                    volume_ml=item.get("volume_ml"),
                    weight_g=item.get("weight_g"),
                    calories_kcal=item.get("calories_kcal"),
                    sort_order=index * 10,
                    has_sizes=supports_sizes(
                        default_size_option_payloads(
                            base_price_cents=item["price_cents"],
                            product_type=category_slug,
                        )
                    ),
                    has_addons=supports_addons(default_addon_option_payloads() if has_floral_addons else []),
                    size_options_json=serialize_option_payloads(
                        default_size_option_payloads(
                            base_price_cents=item["price_cents"],
                            product_type=category_slug,
                        )
                    ),
                    addon_options_json=serialize_option_payloads(
                        default_addon_option_payloads() if has_floral_addons else []
                    ),
                )
            )

    promo = await session.scalar(select(PromoCode).where(PromoCode.code == "WELCOME10"))
    if promo is None:
        session.add(
            PromoCode(
                code="WELCOME10",
                discount_type=PromoDiscountType.PERCENT,
                discount_value=10,
                max_uses=10000,
                expires_at=datetime.now(timezone.utc) + timedelta(days=365),
            )
        )

    promo_cap = await session.scalar(select(PromoCode).where(PromoCode.code == "BLOOM15"))
    if promo_cap is None:
        session.add(
            PromoCode(
                code="BLOOM15",
                discount_type=PromoDiscountType.PERCENT,
                discount_value=15,
                max_uses=300,
                expires_at=datetime.now(timezone.utc) + timedelta(days=60),
            )
        )

    await session.commit()
