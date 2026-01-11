# services/sheets.py — работа с Google Sheets
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from config import SPREADSHEET_NAME, CREDENTIALS_PATH

scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
credentials = ServiceAccountCredentials.from_json_keyfile_name(CREDENTIALS_PATH, scope)
client = gspread.authorize(credentials)

spreadsheet = client.open(SPREADSHEET_NAME)
worksheet = spreadsheet.sheet1
access_sheet = spreadsheet.worksheet("Доступы")

def get_invoice_data():
    return worksheet.get_all_records()

def get_access_data():
    return access_sheet.get_all_records()
