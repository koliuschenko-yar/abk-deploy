"""
services/db.py — минимальный слой работы с Postgres (Supabase)

Читает DSN из переменной окружения DB_DSN или файла scraper/db.env (формат key=value по строкам).
Даёт функции для авторизации клиентов, обмена инвайт-токена, долгов и выборок накладных.
"""
from __future__ import annotations

import hashlib
import os
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

import bcrypt
import psycopg2
import psycopg2.extras
from dotenv import load_dotenv


load_dotenv()


def _read_db_env_file() -> Optional[str]:
    env_path = os.environ.get(
        "DB_ENV_PATH",
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "scraper", "db.env"),
    )
    if not os.path.exists(env_path):
        return None
    parts: List[str] = []
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts.append(line)
    return " ".join(parts) if parts else None


DB_DSN = os.environ.get("DB_DSN") or _read_db_env_file()
if not DB_DSN:
    raise RuntimeError("Не найден DSN: задайте DB_DSN или файл scraper/db.env")


@contextmanager
def get_conn():
    conn = psycopg2.connect(DB_DSN)
    try:
        yield conn
    finally:
        conn.close()


def _fetch_all(query: str, params: tuple = ()) -> List[Dict[str, Any]]:
    with get_conn() as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(query, params)
        return cur.fetchall()


def _fetch_one(query: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    with get_conn() as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(query, params)
        return cur.fetchone()


def get_client_by_phone(phone: str) -> Optional[Dict[str, Any]]:
    return _fetch_one(
        """
        select id, name, phone, password_hash, telegram_user_id, tg_linked_at
        from public.clients
        where phone = %s and coalesce(is_active, true) = true
        """,
        (phone,),
    )


def verify_client_credentials(phone: str, password: str) -> Optional[Dict[str, Any]]:
    client = get_client_by_phone(phone)
    if not client or not client.get("password_hash"):
        return None
    try:
        if bcrypt.checkpw(password.encode("utf-8"), client["password_hash"].encode("utf-8")):
            return client
    except Exception:
        return None
    return None


def link_telegram(client_id: int, telegram_user_id: int) -> None:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            update public.clients
            set telegram_user_id = %s, tg_linked_at = now()
            where id = %s
            """,
            (telegram_user_id, client_id),
        )
        conn.commit()


def redeem_invite_token(raw_token: str, telegram_user_id: int) -> Optional[Dict[str, Any]]:
    """
    Обменивает одноразовый токен из deep-link на клиента.
    Возвращает словарь клиента при успехе, иначе None.
    """
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    with get_conn() as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            select ci.id as invite_id, ci.client_id,
                   c.id, c.name, c.phone, c.password_hash
            from public.client_invites ci
            join public.clients c on c.id = ci.client_id
            where ci.token_hash = %s
              and ci.purpose = 'tg_login'
              and ci.used_at is null
              and ci.expires_at > now()
            for update
            """,
            (token_hash,),
        )
        invite = cur.fetchone()
        if not invite:
            return None
        # помечаем использованным и привязываем Telegram
        cur.execute("update public.client_invites set used_at = now() where id = %s", (invite["invite_id"],))
        cur.execute(
            """
            update public.clients
            set telegram_user_id = %s, tg_linked_at = now()
            where id = %s
            """,
            (telegram_user_id, invite["client_id"]),
        )
        conn.commit()
        return {k: invite[k] for k in ("id", "name", "phone")}


def sum_debt_by_phone(phone: str) -> float:
    row = _fetch_one(
        """
        select
          coalesce(sum(case when sender_phone = %s and coalesce(sender_paid,false)=false then sender_debt else 0 end),0) +
          coalesce(sum(case when recipient_phone = %s and coalesce(recipient_paid,false)=false then recipient_debt else 0 end),0)
            as debt
        from public.orders
        where (sender_phone = %s and coalesce(sender_paid,false)=false)
           or (recipient_phone = %s and coalesce(recipient_paid,false)=false)
        """,
        (phone, phone, phone, phone),
    )
    return float(row["debt"]) if row and row.get("debt") is not None else 0.0


def _amount_value(row: Dict[str, Any]) -> float:
    for key in ("total_amount", "waybill_amount", "calculated_cost"):
        if row.get(key) is not None:
            return float(row[key] or 0)
    return 0.0


def list_active_orders(phone: str) -> List[Dict[str, Any]]:
    return _fetch_all(
        """
        select
          o.id,
          o.order_date,
          o.waybill_number,
          o.sender_phone,
          o.recipient_phone,
          o.paid_status_id,
          ps.name as paid_status_name,
          o.total_amount,
          o.waybill_amount,
          o.calculated_cost,
          o.last_station_text,
          o.last_eta_delivery,
          o.hide_amount_for_recipient
        from public.orders o
        left join public.ref_paid_statuses ps on ps.id = o.paid_status_id
        where (o.sender_phone = %s or o.recipient_phone = %s)
          and o.current_status_id in (1,2,3) -- Новая, В пути, Прибыл
        order by o.created_at desc
        limit 50
        """,
        (phone, phone),
    )


def list_history_orders(phone: str) -> List[Dict[str, Any]]:
    return _fetch_all(
        """
        select
          o.id,
          o.order_date,
          o.waybill_number,
          o.sender_phone,
          o.recipient_phone,
          o.paid_status_id,
          ps.name as paid_status_name,
          o.total_amount,
          o.waybill_amount,
          o.calculated_cost,
          o.hide_amount_for_recipient
        from public.orders o
        left join public.ref_paid_statuses ps on ps.id = o.paid_status_id
        where (o.sender_phone = %s or o.recipient_phone = %s)
          and o.current_status_id = 4
        order by o.created_at desc
        limit 50
        """,
        (phone, phone),
    )


def format_amount(val: Optional[float]) -> str:
    if val is None:
        return "0"
    try:
        return f"{float(val):,.0f}".replace(",", " ")
    except Exception:
        return str(val)


def amount_for_row(row: Dict[str, Any], hide: bool) -> str:
    if hide:
        return "скрыто"
    return format_amount(_amount_value(row))
