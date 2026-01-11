#!/usr/bin/env python3
import json
import logging
import os
import sys
import time

import psycopg2
import psycopg2.extras
from dotenv import load_dotenv

from location_scraper_standalone import get_location  # функция парсинга

load_dotenv("scraper/db.env")
DB_DSN = os.getenv("DB_DSN", "postgresql://postgres.txufkmaxkegtoipkpvcx:carbyx-5zyzso-ridjuM@aws-1-ap-southeast-2.pooler.supabase.com:5432/postgres")
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "600"))  # по умолчанию 10 минут
FORCE_RUN = os.getenv("FORCE_RUN", "0") == "1"           # если 1 — игнорируем окно 06:00 UTC
RETRY_DELAY = int(os.getenv("RETRY_DELAY", "30"))        # пауза между ошибками/реконнектами

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


def fetch_pending(conn):
    """
    Берём вагоны "В пути" (2) с номером вагона/накладной.
    Логика обновления:
      - если last_location_log_id пустой — брать сразу;
      - иначе обновлять только в 06:00 UTC и только если дата последнего обновления меньше сегодняшней (UTC).
    """
    with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
        cur.execute(
            """
          select distinct on (wt.wagon_number)
                 wt.wagon_number,
                 wt.wagon_waybill_number,
                 wt.origin_station_code,
                 wt.destination_station_code,
                 wt.last_status_id,
                 o.id as order_id,
                 o.last_location_log_id,
                 o.updated_at as order_updated_at
          from public.wagon_tracking wt
          join public.orders o
            on o.wagon_number = wt.wagon_number
          where wt.last_status_id = 2
            and coalesce(wt.wagon_number,'') <> ''
            and coalesce(wt.wagon_waybill_number,'') <> ''
            and (
              %(force)s = true
              or o.last_location_log_id is null
              or (
                date_part('hour', now() at time zone 'UTC') = 6
                and (now() at time zone 'UTC')::date > (o.updated_at at time zone 'UTC')::date
              )
            )
          order by wt.wagon_number, o.updated_at desc;
        """,
            {"force": FORCE_RUN},
        )
        rows = cur.fetchall()
        logger.info("[fetch_pending] force=%s got=%s rows", FORCE_RUN, len(rows))
        return rows


def mark_arrived(conn, wagon_number):
    """Если скрапер вернул пустой ответ — считаем, что вагон прибыл."""
    with conn.cursor() as cur:
        cur.execute(
            """
            update public.orders
               set current_status_id = 3,
                   updated_at        = now()
             where wagon_number = %s;

            update public.wagon_tracking
               set last_status_id = 3,
                   updated_at     = now()
             where wagon_number = %s;
            """,
            (wagon_number, wagon_number),
        )
    conn.commit()


def insert_location_and_update(conn, tracking_row, headers, rows):
    """
    rows[-1] ожидается в формате:
    [wagon, operation_code, operation_date, operation_station, loading_station, eta_delivery]
    """
    wagon = tracking_row["wagon_number"]
    waybill = tracking_row["wagon_waybill_number"]

    # insert в wagon_locations и берём id для привязки к orders
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into public.wagon_locations (
              wagon_number,
              wagon_waybill_number,
              origin_station_code,
              destination_station_code,
              raw_headers,
              raw_rows
            ) values (%s, %s, %s, %s, %s::jsonb, %s::jsonb)
            returning id;
            """,
            (
                wagon,
                waybill,
                tracking_row["origin_station_code"],
                tracking_row["destination_station_code"],
                json.dumps(headers),
                json.dumps(rows),
            ),
        )
        log_id = cur.fetchone()[0]

    # разбор последней строки
    last_row = rows[-1] if rows else []
    op_code = last_row[1] if len(last_row) > 1 else None
    op_date = last_row[2] if len(last_row) > 2 else None
    op_station = last_row[3] if len(last_row) > 3 else None
    load_stat = last_row[4] if len(last_row) > 4 else None
    eta_deliv = last_row[5] if len(last_row) > 5 else None

    # обновляем все заказы с этим вагоном
    with conn.cursor() as cur:
        cur.execute(
            """
            update public.orders
               set last_location_log_id    = %s,
                   last_station_text       = coalesce(%s, last_station_text),
                   last_event_text         = coalesce(%s, last_event_text),
                   last_operation_code     = coalesce(%s, last_operation_code),
                   last_operation_date     = coalesce(%s, last_operation_date),
                   last_operation_station  = coalesce(%s, last_operation_station),
                   last_loading_station    = coalesce(%s, last_loading_station),
                   last_eta_delivery       = coalesce(%s, last_eta_delivery),
                   updated_at              = now()
             where wagon_number = %s;

            update public.wagon_tracking
               set last_status_id = 2, -- "В пути"
                   updated_at     = now()
             where wagon_number = %s;
            """,
            (
                log_id,
                op_station,
                op_code,
                op_code,
                op_date,
                op_station,
                load_stat,
                eta_deliv,
                wagon,
                wagon,
            ),
        )
    conn.commit()


def process_one(conn, row):
    try:
        headers, rows = get_location(
            row["wagon_waybill_number"],
            str(row["origin_station_code"]),
            row["wagon_number"],
        )
        if headers:
            insert_location_and_update(conn, row, headers, rows)
            logger.info("[OK] %s %s %s", row["wagon_number"], row["wagon_waybill_number"], row["origin_station_code"])
        else:
            logger.warning("[EMPTY] %s %s %s", row["wagon_number"], row["wagon_waybill_number"], row["origin_station_code"])
            mark_arrived(conn, row["wagon_number"])
    except Exception as e:
        logger.exception("process_one failed for %s: %s", row.get("wagon_number"), e)
        conn.rollback()


def get_conn():
    while True:
        try:
            return psycopg2.connect(DB_DSN)
        except Exception as e:
            logger.exception("DB connect failed: %s", e)
            time.sleep(RETRY_DELAY)


def run_forever():
    while True:
        conn = get_conn()
        try:
            while True:
                rows = fetch_pending(conn)
                for r in rows:  # последовательно
                    process_one(conn, r)
                time.sleep(POLL_INTERVAL)
        except Exception as e:
            logger.exception("Loop failed: %s", e)
            try:
                conn.close()
            except Exception:
                pass
            time.sleep(RETRY_DELAY)


if __name__ == "__main__":
    run_forever()
