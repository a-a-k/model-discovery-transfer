"""Seed public-API fixtures and independently reconcile write effects."""
import base64
import datetime as dt
import hashlib
import re
import subprocess
import uuid

import requests

BASE = "http://127.0.0.1:18080"
FIN = "/fineract-provider/api/v1/"
TRIP = "G1234"
ROUTE = {"from": "Su Zhou", "to": "Shang Hai"}
FIN_DATE = {"locale": "en", "dateFormat": "yyyy-MM-dd"}
OPEN_DATE = "2025-01-10"


def key(text):
    return uuid.uuid5(uuid.NAMESPACE_URL, "transfer-study/" + text).hex


class ContactServerError(RuntimeError):
    def __init__(self,status):
        self.status=status
        super().__init__(f"Passenger contact HTTP {status}")


def request(method, path, headers, body=None):
    res = requests.request(method, BASE + path, headers=headers, json=body, timeout=24)
    if path=="/api/v1/contactservice/contacts" and 500<=res.status_code<600:
        raise ContactServerError(res.status_code)
    if not res.ok:
        try:
            details = res.json()
            reason = [(e.get("parameterName"), e.get("defaultUserMessage"), e.get("userMessageGlobalisationCode"))
                      for e in details.get("errors", [])] or details.get("defaultUserMessage") or details.get("msg")
        except (ValueError, AttributeError):
            reason = res.reason
        raise RuntimeError(f"{path.split('?')[0]} HTTP {res.status_code}: {str(reason)[:950]}")
    return res.json()


class Fixtures:
    def __init__(self, system, namespace):
        self.system = system
        self.namespace = namespace
        self.headers = {"Content-Type": "application/json"}
        if system == "fineract":
            auth = base64.b64encode(b"mifos:password").decode()
            self.headers.update({"Authorization": "Basic " + auth, "Fineract-Platform-TenantId": "default"})
            self.client = self.fin("clients", {"officeId": 1, "legalFormId": 1, "firstname": "Study",
                "lastname":"Account", "externalId": namespace,
                "active": True, "activationDate": OPEN_DATE, **FIN_DATE})
            self.product = self.fin("savingsproducts", {"name": "Study" + namespace, "shortName": namespace[:4],
                "description": "Study savings account", "currencyCode": "USD", "digitsAfterDecimal": 2,
                "inMultiplesOf": 1, "nominalAnnualInterestRate": 0, "interestCompoundingPeriodType": 1,
                "interestPostingPeriodType": 4, "interestCalculationType": 1,
                "interestCalculationDaysInYearType": 365, "accountingRule": 1, "locale": "en"})
            self.read_account = self.account("read")
            self.expected_balance=23
            self.fin(f"savingsaccounts/{self.read_account}/transactions?command=deposit",{
                "transactionDate":dt.date.today().isoformat(),"transactionAmount":self.expected_balance,
                "paymentTypeId":1,**FIN_DATE})
            query=f"select account_balance_derived from m_savings_account where id={self.read_account}"
            balance=subprocess.check_output(["bash","scripts/fineract.sh","sql",query],text=True,timeout=30)
            if float(balance.strip())!=self.expected_balance:
                raise ValueError("Read fixture balance was not established in PostgreSQL")
        else:
            self.refresh_ticket_identity()
            self.date = (dt.date.today() + dt.timedelta(days=7)).isoformat()
            self.ticket_pool = []

    def refresh_ticket_identity(self):
        self.headers.pop("Authorization", None)
        auth = self.ticket("POST", "/api/v1/users/login", {"username": "fdse_microservice", "password": "111111"})
        self.user = auth["userId"]
        self.headers["Authorization"] = "Bearer " + auth["token"]

    def register_ticket_user(self, index):
        username = "capacity" + key(f"{self.namespace}/{index}")[:18]
        password = key(f"{self.namespace}/password/{index}")
        self.ticket("POST", "/api/v1/userservice/users/register", {"userName":username,"password":password,
            "gender":1,"documentType":1,"documentNum":key(username)[:18],"email":username+"@example.invalid"})
        auth = self.ticket("POST", "/api/v1/users/login", {"username":username,"password":password})
        return auth["userId"], "Bearer " + auth["token"]

    def fin(self, path, body):
        return request("POST", FIN + path, self.headers, body)["resourceId"]

    def account(self, token):
        account = self.fin("savingsaccounts", {"clientId": self.client, "productId": self.product,
            "submittedOnDate": OPEN_DATE, "externalId": key(self.namespace + token), **FIN_DATE})
        for cmd, field in [("approve", "approvedOnDate"), ("activate", "activatedOnDate")]:
            self.fin(f"savingsaccounts/{account}?command={cmd}", {field: OPEN_DATE, **FIN_DATE})
        return int(account)

    def ticket(self, method, path, body=None):
        answer = request(method, path, self.headers, body)
        if answer.get("status") != 1:
            raise ValueError(f"{path} rejected: {answer.get('msg')}")
        return answer["data"]

    def item(self, op, tag, travel_date=None, customer=None, *, deposit_account=None):
        row = {"id": key(tag), "trace": hashlib.sha256(("trace/"+tag).encode()).hexdigest()[:32],
            "op": op, "method": "POST"}
        if op == "read-account":
            row.update(method="GET", path=FIN+f"savingsaccounts/{self.read_account}", account=self.read_account,
                expected_balance=self.expected_balance)
        elif op == "deposit":
            account = self.account(tag) if deposit_account is None else deposit_account
            row.update(path=FIN+f"savingsaccounts/{account}/transactions?command=deposit", account=account,
                       body={"transactionDate": dt.date.today().isoformat(), "transactionAmount": 17,
                             "paymentTypeId":1, **FIN_DATE})
        elif op == "search":
            row.update(path="/api/v1/travelservice/trips/left", trip=TRIP, body={"startPlace":ROUTE["from"],
                "endPlace":ROUTE["to"], "departureTime":travel_date or self.date})
        else:
            document = row["id"][:18]
            user, authorization = customer or (self.user, self.headers["Authorization"])
            headers = {**self.headers,"Authorization":authorization}
            answer = request("POST", "/api/v1/contactservice/contacts", headers, {"accountId":user,
                "name":"Study"+document[:8], "documentType":1, "documentNumber":document,"phoneNumber":"10000000000"})
            if answer.get("status") != 1:
                raise ValueError("Train Ticket refused the reservation contact fixture")
            if customer:
                row["headers"]={"Authorization": authorization}
            row.update(path="/api/v1/preserveservice/preserve", document=document, user=user, trip=TRIP,
                date=travel_date or self.date, body={"accountId":user,"contactsId":answer["data"]["id"],"date":travel_date or self.date,
                    **ROUTE,"tripId":TRIP,"seatType":"3","assurance":"0","foodType":"0"})
        return row

    def audit(self, rows, *, diagnostics=None):
        writes = [row for row in rows if row["op"] in ("deposit", "reserve")]
        if not writes:
            return {}
        if self.system == "fineract":
            ids = ",".join(str(int(r["account"])) for r in writes)
            query = f"""select a.id, count(t.id), coalesce(sum(t.amount),0),
                coalesce(a.account_balance_derived,0), coalesce(min(t.id),0)
                from m_savings_account a left join m_savings_account_transaction t
                on t.savings_account_id=a.id and t.transaction_type_enum=1 and t.is_reversed=false
                where a.id in ({ids}) group by a.id,a.account_balance_derived"""
        else:
            docs = [r["document"] for r in writes]
            if any(not re.fullmatch("[0-9a-f]{18}", d) for d in docs):
                raise ValueError("Invalid synthetic document id")
            joined = ",".join("'"+d+"'" for d in docs)
            query = f"""select contacts_document_number,id,account_id,train_number,left(travel_date,10),status,
                from_station,to_station from orders where contacts_document_number in ({joined})"""
        process = subprocess.run(["bash", f"scripts/{self.system}.sh", "sql", query],
                                 capture_output=True, text=True, timeout=45)
        if diagnostics is not None:
            diagnostics.update(exit_code=process.returncode, stderr=process.stderr[-4000:],
                               stdout_rows=len(process.stdout.splitlines()))
            if self.system == "fineract":
                diagnostics["connection"] = "local_bootstrap_role_read_only"
        process.check_returncode()
        data = process.stdout.splitlines()
        groups = {}
        for line in data:
            columns=line.split("\t")
            groups.setdefault(columns[0],[]).append(columns[1:])
        result = {}
        for row in writes:
            if self.system == "fineract":
                vals=groups.get(str(row["account"]),[])
                if not vals:
                    result[row["id"]]={"effect":None,"audit":"missing_fixture"}
                    continue
                count,amount,balance,receipt=vals[0]
                result[row["id"]]={"effect":int(count)==1 and float(amount)==17 and float(balance)==17,
                    "count":int(count),"amount":amount,"balance":balance,"receipt":receipt}
            else:
                vals=groups.get(row["document"],[])
                effect=(len(vals)==1 and vals[0][1:]==[row["user"],row["trip"],row["date"],"0","suzhou","shanghai"])
                result[row["id"]]={"effect":effect,"count":len(vals)}
        return result
