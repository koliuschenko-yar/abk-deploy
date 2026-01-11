#!/usr/bin/env python3
import argparse
import csv
import re
import sys
import time
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options

SITE_URL = "https://iservice.railways.kz"

def get_location(invoice_number: str, station_code: str, wagon_number: str):
    chrome_options = Options()
    chrome_options.add_argument('--headless')
    chrome_options.add_argument('--no-sandbox')
    chrome_options.add_argument('--disable-dev-shm-usage')
    driver = webdriver.Chrome(options=chrome_options)

    try:
        driver.get(SITE_URL)
        time.sleep(2)

        # Заполняем форму
        driver.find_element(By.NAME, "invoice").send_keys(invoice_number)
        driver.find_element(By.NAME, "stan_pogr").send_keys(station_code)
        driver.find_element(By.NAME, "wagon").send_keys(wagon_number)

        # Капча “a + b”
        captcha_question = ''
        for div in driver.find_elements(By.CLASS_NAME, "form-group"):
            if '+' in div.text:
                captcha_question = div.text
                break
        nums = re.findall(r'(\d+)', captcha_question)
        captcha_answer = str(sum(map(int, nums))) if len(nums) == 2 else ''
        driver.find_element(By.NAME, "captcha").send_keys(captcha_answer)

        # Кнопка
        driver.find_element(By.ID, "mybutton").click()
        time.sleep(3)

        # Парс таблицы
        try:
            table = driver.find_element(By.TAG_NAME, "table")
            headers = [th.text for th in table.find_elements(By.TAG_NAME, "th")]
            rows = []
            for tr in table.find_elements(By.TAG_NAME, "tr")[1:]:
                row = [td.text for td in tr.find_elements(By.TAG_NAME, "td")]
                if row:
                    rows.append(row)
            return headers, rows
        except Exception:
            return [], []
    finally:
        driver.quit()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wagon",  required=True, help="Номер вагона")
    ap.add_argument("--waybill", required=True, help="№ накладной вагона (invoice)")
    ap.add_argument("--origin", required=True, help="Код станции отправления")
    ap.add_argument("--out", help="Путь для сохранения CSV (иначе stdout)")
    args = ap.parse_args()

    headers, rows = get_location(args.waybill, args.origin, args.wagon)
    if not headers:
        print("Нет данных или не распознана таблица", file=sys.stderr)
        sys.exit(1)

    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            writer.writerows(rows)
    else:
        writer = csv.writer(sys.stdout)
        writer.writerow(headers)
        writer.writerows(rows)

if __name__ == "__main__":
    main()
