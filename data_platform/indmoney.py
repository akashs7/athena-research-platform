"""Read-only INDstocks market data. Never use a broker symbol as a contract key."""
import csv
import io
import math
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import pyotp
import requests

from research.quotes import contract_key

INDEX = "NIDX_40000001"
IST = ZoneInfo("Asia/Kolkata")


class LoginRejected(Exception):
    """Stop automatic retries to avoid MPIN lockouts."""


class Client:
    def __init__(self, http=None):
        self.http = http or requests.Session()
        self.token = self.day = None
        self.expires = 0

    def login(self, credentials, now):
        day = now.astimezone(IST).date()
        if self.day == day and now.timestamp() < self.expires:
            return
        otp = pyotp.TOTP(credentials["INDMONEY_TOTP_SECRET"]).at(now)
        response = self.http.post("https://api.indmoney.com/generate/token",
            headers={"x-api-key": credentials["INDMONEY_CLIENT_ID"]},
            json={"mpin": credentials["INDMONEY_MPIN"], "totp": otp},
            timeout=10, allow_redirects=False)
        if 400 <= response.status_code < 500 and response.status_code != 429:
            raise LoginRejected
        response.raise_for_status()
        data = response.json()
        expiry = int(data["expires_in"])
        if not data.get("token") or expiry <= now.timestamp():
            raise LoginRejected
        self.token, self.day, self.expires = data["token"], day, expiry

    def get(self, path, params, timeout):
        if not self.token:
            raise LoginRejected
        response = self.http.get("https://api.indstocks.com/market/" + path,
            params=params, headers={"Authorization": self.token},
            timeout=timeout, allow_redirects=False)
        if response.status_code in (401, 403):
            raise LoginRejected
        response.raise_for_status()
        return response

    def instruments(self, source):
        content = self.get("instruments", {"source": source}, 30).content
        return csv.DictReader(io.StringIO(content.decode("utf-8-sig")))

    def master(self):
        return contracts(self.instruments("fno"))

    def quotes(self, codes):
        response = self.get("quotes/full", {"scrip-codes": ",".join([INDEX, *codes])}, 4)
        return response.json()


def contracts(rows):
    result, ambiguous = {}, set()
    for row in rows:
        if (row["EXCH"] != "NSE" or row["INSTRUMENT_NAME"] != "OPTIDX"
                or row["UNDERLYING_SCRIP_NAME"].strip().upper() != "NIFTY"
                or row["OPTION_TYPE"] not in ("CE", "PE")):
            continue
        try:
            expiry = datetime.strptime(row["EXPIRY_DATE"].split()[0], "%m/%d/%Y").date()
            strike = Decimal(row["STRIKE_PRICE"])
            lot = int(row["LOT_UNITS"])
            tick = float(row["TICK_SIZE"]) / 100
            token = row["SECURITY_ID"].strip()
            if not (strike.is_finite() and strike > 0 and lot > 0 and 0 < tick < math.inf
                    and token.isdigit()):
                continue
        except (ValueError, IndexError, InvalidOperation, AttributeError):
            continue
        key = contract_key(expiry.isoformat(), strike, row["OPTION_TYPE"], lot)
        code = "NFO_" + token
        if key in result and result[key]["code"] != code:
            ambiguous.add(key)
        result[key] = dict(code=code, expiry=expiry.isoformat(), strike=float(strike), tick=tick)
    for key in ambiguous:
        del result[key]
    return result


def number(value):
    try:
        n = float(str(value).replace(",", ""))
        return n if math.isfinite(n) and n > 0 else None
    except ValueError:
        return None


def best_book(item, code):
    market = item.get("market_depth") or {}
    levels = market.get(code, market).get("depth", [])
    def best(side, choose):
        prices = []
        for level in levels:
            order = level.get(side) or {}
            price = number(order.get("price"))
            if price and number(order.get("quantity")):
                prices.append(price)
        return choose(prices, default=None)
    bid, ask = best("buy", max), best("sell", min)
    return [bid, ask] if bid and ask and bid <= ask else None


def normalize(payload, selected):
    data = payload.get("data") or {}
    index = data.get(INDEX)
    spot = number(index.get("live_price")) if isinstance(index, dict) else None
    books = {}
    for key, code in selected.items():
        try:
            books[key] = best_book(data.get(code) or {}, code)
        except (AttributeError, TypeError):
            books[key] = None
    return dict(spot=spot, books=books, codes=selected)
