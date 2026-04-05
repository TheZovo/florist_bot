from __future__ import annotations

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.bot import send_to_user
from app.config import settings
from app.database import SessionLocal
from app.models import Order, OrderStatus, OrderType, User
from app.services.app_settings import get_app_settings, render_text
from app.services.order_management import apply_order_status, find_order_by_number, today_local_date
from app.services.users import get_or_create_user_by_telegram

barista_dp = Dispatcher()
barista_bot = Bot(token=settings.STAFF_BOT_TOKEN) if settings.STAFF_BOT_TOKEN else None


def _name_from_user(message: Message) -> str | None:
    if not message.from_user:
        return None
    first_name = message.from_user.first_name or ""
    last_name = message.from_user.last_name or ""
    full_name = f"{first_name} {last_name}".strip()
    return full_name or None


async def _get_barista(session: AsyncSession, telegram_id: int) -> User | None:
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    return result.scalar_one_or_none()


async def _ensure_barista(session: AsyncSession, telegram_id: int) -> User | None:
    user = await _get_barista(session, telegram_id)
    if user is None or not user.is_barista:
        return None
    return user


def _money(cents: int) -> str:
    return f"{cents / 100:.2f} BYN"


def _setting_text(value: str | None, fallback: str) -> str:
    normalized = (value or "").strip()
    return normalized or fallback


def _order_type_label(order_type: OrderType, app_settings) -> str:
    if order_type == OrderType.DELIVERY:
        return _setting_text(app_settings.order_type_delivery_label, "Доставка")
    return _setting_text(app_settings.order_type_pickup_label, "Самовывоз")


def _status_label(status: OrderStatus, app_settings) -> str:
    labels = {
        OrderStatus.NEW: _setting_text(app_settings.order_status_new_label, "Новый"),
        OrderStatus.IN_PROGRESS: _setting_text(app_settings.order_status_in_progress_label, "В работе"),
        OrderStatus.READY: _setting_text(app_settings.order_status_ready_label, "Готов"),
        OrderStatus.EN_ROUTE: _setting_text(app_settings.order_status_en_route_label, "В пути"),
        OrderStatus.COMPLETED: _setting_text(app_settings.order_status_completed_label, "Завершен"),
        OrderStatus.CANCELLED: _setting_text(app_settings.order_status_cancelled_label, "Отменен"),
    }
    return labels.get(status, status.value)


async def _load_app_settings(session: AsyncSession | None = None):
    if session is not None:
        return await get_app_settings(session)

    async with SessionLocal() as local_session:
        return await get_app_settings(local_session)


def _order_keyboard(order: Order, app_settings) -> InlineKeyboardMarkup | None:
    if order.status in {OrderStatus.COMPLETED, OrderStatus.CANCELLED}:
        return None

    buttons: list[InlineKeyboardButton] = []
    if order.status == OrderStatus.NEW:
        buttons.append(
            InlineKeyboardButton(
                text=_setting_text(app_settings.barista_action_take_text, "🌿 Собирать"),
                callback_data=f"barista:take:{order.id}",
            )
        )
    if order.status in {OrderStatus.NEW, OrderStatus.IN_PROGRESS}:
        buttons.append(
            InlineKeyboardButton(
                text=_setting_text(app_settings.barista_action_ready_text, "✅ Готов к выдаче"),
                callback_data=f"barista:ready:{order.id}",
            )
        )
    if order.status == OrderStatus.READY and order.order_type == OrderType.DELIVERY:
        buttons.append(
            InlineKeyboardButton(
                text=_setting_text(app_settings.barista_action_route_text, "🚚 Передан курьеру"),
                callback_data=f"barista:route:{order.id}",
            )
        )
    if order.status in {OrderStatus.READY, OrderStatus.EN_ROUTE}:
        buttons.append(
            InlineKeyboardButton(
                text=_setting_text(app_settings.barista_action_done_text, "🎉 Выдан"),
                callback_data=f"barista:done:{order.id}",
            )
        )
    buttons.append(
        InlineKeyboardButton(
            text=_setting_text(app_settings.barista_action_cancel_text, "✖️ Отменить"),
            callback_data=f"barista:cancel:{order.id}",
        )
    )

    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def _pickup_text(order: Order, app_settings) -> str:
    if order.pickup_label:
        return order.pickup_label
    if order.scheduled_for is not None:
        return order.scheduled_for.strftime("%d.%m %H:%M")
    return _setting_text(app_settings.pickup_asap_text, "Как можно скорее")


def _optional_money_line(label: str, cents: int) -> str:
    if not cents:
        return ""
    return f"{label}: {_money(cents)}\n"


def _optional_text_line(label: str, value: str | None) -> str:
    normalized = (value or "").strip()
    if not normalized:
        return ""
    return f"{label}: {normalized}\n"


def _build_order_context(order: Order, app_settings) -> dict[str, str]:
    return {
        "order_number": order.order_number,
        "status_label": _status_label(order.status, app_settings),
        "order_type_label": _order_type_label(order.order_type, app_settings),
        "contact_name": order.contact_name or _setting_text(app_settings.order_contact_name_fallback, "Без имени"),
        "contact_phone": order.contact_phone or _setting_text(app_settings.order_contact_phone_fallback, "-"),
        "pickup_label": _pickup_text(order, app_settings),
        "items_list": "\n".join(f"• {item.name_snapshot} x{item.qty}" for item in order.items)
        or _setting_text(app_settings.order_empty_items_text, "• Нет позиций"),
        "total": _money(order.total_cents),
        "discount_total": _money(order.discount_cents),
        "final_total": _money(order.final_cents),
        "promo_discount": _money(order.promo_discount_cents),
        "loyalty_discount": _money(order.loyalty_discount_cents),
        "bonus_spent": _money(order.bonus_spent_cents),
        "bonus_earned": _money(order.bonus_earned_cents),
        "promo_line": _optional_money_line(
            _setting_text(app_settings.order_promo_label, "Промо"),
            order.promo_discount_cents,
        ),
        "loyalty_line": _optional_money_line(
            _setting_text(app_settings.order_loyalty_label, "Лояльность"),
            order.loyalty_discount_cents,
        ),
        "bonus_spent_line": _optional_money_line(
            _setting_text(app_settings.order_bonus_spent_label, "Списано бонусами"),
            order.bonus_spent_cents,
        ),
        "bonus_earned_line": _optional_money_line(
            _setting_text(app_settings.order_bonus_earned_label, "К начислению бонусов"),
            order.bonus_earned_cents,
        ),
        "note_line": _optional_text_line(
            _setting_text(app_settings.order_note_label, "Комментарий клиента"),
            order.note,
        ),
        "delivery_address_block": (
            f"\n{_setting_text(app_settings.order_delivery_address_label, 'Адрес')}: {order.delivery_address}"
            if order.delivery_address
            else ""
        ),
        "delivery_comment_block": (
            f"\n{_setting_text(app_settings.order_delivery_comment_label, 'Комментарий к доставке')}: {order.delivery_comment}"
            if order.delivery_comment
            else ""
        ),
    }


def _order_text(order: Order, app_settings) -> str:
    return render_text(app_settings.barista_order_card_text, **_build_order_context(order, app_settings))


async def _load_order(session: AsyncSession, order_id: int) -> Order | None:
    result = await session.execute(
        select(Order)
        .options(joinedload(Order.user), joinedload(Order.branch), joinedload(Order.items))
        .where(Order.id == order_id)
    )
    return result.unique().scalar_one_or_none()


def _customer_status_message(order: Order, app_settings) -> str:
    context = _build_order_context(order, app_settings)
    template_map = {
        OrderStatus.IN_PROGRESS: app_settings.customer_status_in_progress_text,
        OrderStatus.READY: app_settings.customer_status_ready_text,
        OrderStatus.EN_ROUTE: app_settings.customer_status_en_route_text,
        OrderStatus.COMPLETED: app_settings.customer_status_completed_text,
        OrderStatus.CANCELLED: app_settings.customer_status_cancelled_text,
    }
    template = template_map.get(order.status)
    if template:
        return render_text(template, **context)
    return render_text("ℹ️ Статус заказа №{order_number} обновлен: {status_label}.", **context)


async def send_to_baristas(text: str, order_id: int | None = None) -> None:
    if barista_bot is None:
        return

    chat_ids: set[int] = set()
    if settings.STAFF_CHAT_ID is not None:
        chat_ids.add(settings.STAFF_CHAT_ID)

    async with SessionLocal() as session:
        result = await session.execute(select(User.telegram_id).where(User.is_barista.is_(True)))
        chat_ids.update(row[0] for row in result.all())
        order = await _load_order(session, order_id) if order_id is not None else None
        app_settings = await get_app_settings(session)

    reply_markup = _order_keyboard(order, app_settings) if order is not None else None
    for chat_id in chat_ids:
        try:
            await barista_bot.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup)
        except Exception:
            continue


@barista_dp.message(CommandStart())
async def start_command(message: Message) -> None:
    app_settings = await _load_app_settings()
    await message.answer(render_text(app_settings.barista_start_text))


@barista_dp.message(Command("login"))
async def login_command(message: Message) -> None:
    if not message.from_user:
        return

    async with SessionLocal() as session:
        app_settings = await get_app_settings(session)
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or parts[1].strip() != settings.STAFF_SECRET:
            await message.answer(render_text(app_settings.barista_login_invalid_text))
            return

        user = await get_or_create_user_by_telegram(
            session=session,
            telegram_id=message.from_user.id,
            username=message.from_user.username,
            full_name=_name_from_user(message),
        )
        user.is_barista = True
        await session.commit()

        await message.answer(render_text(app_settings.barista_login_success_text))


@barista_dp.message(Command("logout"))
async def logout_command(message: Message) -> None:
    if not message.from_user:
        return

    async with SessionLocal() as session:
        app_settings = await get_app_settings(session)
        user = await _get_barista(session, message.from_user.id)
        if user is None:
            await message.answer(render_text(app_settings.barista_user_not_found_text))
            return
        user.is_barista = False
        await session.commit()

        await message.answer(render_text(app_settings.barista_logout_text))


@barista_dp.message(Command("queue"))
async def queue_command(message: Message) -> None:
    if not message.from_user:
        return

    async with SessionLocal() as session:
        app_settings = await get_app_settings(session)
        barista = await _ensure_barista(session, message.from_user.id)
        if barista is None:
            await message.answer(render_text(app_settings.barista_access_denied_text))
            return

        result = await session.execute(
            select(Order)
            .options(joinedload(Order.user), joinedload(Order.branch), joinedload(Order.items))
            .where(~Order.status.in_([OrderStatus.COMPLETED, OrderStatus.CANCELLED]))
            .order_by(Order.created_at.asc())
            .limit(20)
        )
        orders = result.unique().scalars().all()

        if not orders:
            await message.answer(render_text(app_settings.barista_queue_empty_text))
            return

        await message.answer(
            render_text(app_settings.barista_queue_summary_text, orders_count=len(orders))
        )
        for order in orders:
            await message.answer(_order_text(order, app_settings), reply_markup=_order_keyboard(order, app_settings))


@barista_dp.message(Command("order"))
async def order_command(message: Message) -> None:
    if not message.from_user:
        return

    async with SessionLocal() as session:
        app_settings = await get_app_settings(session)
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2:
            await message.answer(render_text(app_settings.barista_order_usage_text))
            return

        barista = await _ensure_barista(session, message.from_user.id)
        if barista is None:
            await message.answer(render_text(app_settings.barista_access_denied_text))
            return

        order = await find_order_by_number(session, parts[1].strip(), prefer_today=True)
        if order is None:
            await message.answer(render_text(app_settings.barista_order_not_found_text))
            return

        await message.answer(_order_text(order, app_settings), reply_markup=_order_keyboard(order, app_settings))


@barista_dp.message(Command("today"))
async def today_command(message: Message) -> None:
    if not message.from_user:
        return

    async with SessionLocal() as session:
        app_settings = await get_app_settings(session)
        barista = await _ensure_barista(session, message.from_user.id)
        if barista is None:
            await message.answer(render_text(app_settings.barista_access_denied_text))
            return

        result = await session.execute(select(Order).where(Order.order_day == today_local_date()))
        orders = result.scalars().all()

        if not orders:
            await message.answer(render_text(app_settings.barista_today_empty_text))
            return

        counts: dict[OrderStatus, int] = {status: 0 for status in OrderStatus}
        revenue_cents = 0
        for order in orders:
            counts[order.status] += 1
            if order.status == OrderStatus.COMPLETED:
                revenue_cents += order.final_cents

        await message.answer(
            render_text(
                app_settings.barista_today_summary_text,
                orders_count=len(orders),
                new_count=counts[OrderStatus.NEW],
                in_progress_count=counts[OrderStatus.IN_PROGRESS],
                ready_count=counts[OrderStatus.READY],
                en_route_count=counts[OrderStatus.EN_ROUTE],
                completed_count=counts[OrderStatus.COMPLETED],
                cancelled_count=counts[OrderStatus.CANCELLED],
                revenue_total=_money(revenue_cents),
            )
        )


@barista_dp.callback_query(F.data.startswith("barista:"))
async def order_callback(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.data:
        return

    async with SessionLocal() as session:
        app_settings = await get_app_settings(session)

        _, action, order_id_raw = callback.data.split(":", 2)
        try:
            order_id = int(order_id_raw)
        except ValueError:
            await callback.answer(render_text(app_settings.barista_invalid_order_id_text), show_alert=True)
            return

        status_map = {
            "take": OrderStatus.IN_PROGRESS,
            "ready": OrderStatus.READY,
            "route": OrderStatus.EN_ROUTE,
            "done": OrderStatus.COMPLETED,
            "cancel": OrderStatus.CANCELLED,
        }
        new_status = status_map.get(action)
        if new_status is None:
            await callback.answer(render_text(app_settings.barista_unknown_action_text), show_alert=True)
            return

        barista = await _ensure_barista(session, callback.from_user.id)
        if barista is None:
            await callback.answer(render_text(app_settings.barista_access_denied_text), show_alert=True)
            return

        order = await _load_order(session, order_id)
        if order is None:
            await callback.answer(render_text(app_settings.barista_order_not_found_text), show_alert=True)
            return

        if order.status in {OrderStatus.COMPLETED, OrderStatus.CANCELLED}:
            await callback.answer(render_text(app_settings.barista_order_closed_text), show_alert=True)
            return

        if order.order_type != OrderType.DELIVERY and new_status == OrderStatus.EN_ROUTE:
            await callback.answer(render_text(app_settings.barista_delivery_only_status_text), show_alert=True)
            return

        updated_order = await apply_order_status(session, order, new_status)
        refreshed_order = await _load_order(session, updated_order.id)
        if refreshed_order is None:
            await callback.answer(render_text(app_settings.barista_order_reload_error_text), show_alert=True)
            return

    if callback.message is not None:
        try:
            await callback.message.edit_text(
                _order_text(refreshed_order, app_settings),
                reply_markup=_order_keyboard(refreshed_order, app_settings),
            )
        except Exception:
            pass

    if refreshed_order.user is not None:
        await send_to_user(refreshed_order.user.telegram_id, _customer_status_message(refreshed_order, app_settings))

    await callback.answer(
        render_text(
            app_settings.barista_status_updated_text,
            status_label=_status_label(refreshed_order.status, app_settings),
        )
    )
