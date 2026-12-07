"""Deterministic, fictional AML-flavoured data. Everything is loaded THROUGH the inbound interfaces
(so seeding doubles as a smoke test of validation, FK handling and business rules)."""
import random
import time
from datetime import date, timedelta

from . import db, inbound
from .vocab import FX_TO_EUR

SIZES = {"small": (40, 500), "medium": (200, 4000), "large": (800, 25000)}

COUNTRIES = ("FR DE ES IT NL BE LU PT IE AT FI GR PL SE DK NO CH GB US CA JP CN HK SG AE TR RU UA BY IR KP SY CU MM AF PA KY VG "
             "MT CY LV LT EE RO BG HU CZ SK MA TN DZ NG ZA IN BR MX LB PK").split()
CURRENCIES = list(FX_TO_EUR)
COUNTRY_CCY = {"FR": "EUR", "DE": "EUR", "ES": "EUR", "IT": "EUR", "NL": "EUR", "BE": "EUR", "LU": "EUR", "PT": "EUR", "IE": "EUR",
               "AT": "EUR", "FI": "EUR", "GR": "EUR", "MT": "EUR", "CY": "EUR", "LV": "EUR", "LT": "EUR", "EE": "EUR",
               "SK": "EUR", "PL": "PLN", "SE": "SEK", "NO": "NOK", "CH": "CHF", "GB": "GBP", "US": "USD", "CA": "CAD", "JP": "JPY",
               "CN": "CNY", "HK": "HKD", "SG": "SGD", "AE": "AED", "TR": "TRY", "RU": "RUB", "MA": "MAD", "PA": "USD",
               "KY": "USD", "VG": "USD", "IR": "USD", "KP": "USD", "SY": "USD", "CU": "USD"}
RISK = {  # country -> (level, high_very_high, tax_haven, prohibited)
    **{c: ("LOW", 0, 0, 0) for c in "FR DE ES IT NL BE LU PT IE AT FI GR PL SE DK NO CH GB US CA JP SG LV LT EE CZ SK".split()},
    **{c: ("MEDIUM", 0, 0, 0) for c in "MT CY HK RO BG HU TR AE MA TN IN BR MX CN ZA".split()},
    **{c: ("HIGH", 1, 0, 0) for c in "RU UA BY NG LB PK DZ MM AF".split()},
    "PA": ("HIGH", 1, 1, 0), "KY": ("HIGH", 1, 1, 0), "VG": ("HIGH", 1, 1, 0),
    "IR": ("VERY_HIGH", 1, 0, 1), "KP": ("VERY_HIGH", 1, 0, 1), "SY": ("VERY_HIGH", 1, 0, 1), "CU": ("VERY_HIGH", 1, 0, 1)}
HIGH_RISK = [c for c, v in RISK.items() if v[1]]
MCC = {"5411": "Grocery stores, supermarkets", "5812": "Restaurants", "5541": "Service stations", "5311": "Department stores",
       "4111": "Local transport", "4511": "Airlines", "7011": "Hotels, lodging", "5732": "Electronics stores", "5999": "Misc. retail",
       "6010": "Manual cash disbursements", "6011": "Automated cash disbursements", "6051": "Quasi cash / crypto", "7995": "Betting / casinos",
       "4829": "Wire transfers / money orders", "5967": "Direct marketing - inbound", "5944": "Jewelry stores", "5094": "Precious stones & metals",
       "8999": "Professional services", "5817": "Digital goods", "6540": "Stored value card purchase"}
NACE = {"47.11": "Retail sale in non-specialised stores", "56.10": "Restaurants and mobile food service", "62.01": "Computer programming",
        "64.19": "Other monetary intermediation", "64.99": "Other financial service activities", "66.19": "Auxiliary financial activities",
        "41.20": "Construction of buildings", "46.72": "Wholesale of metals and metal ores", "46.48": "Wholesale of watches and jewellery",
        "49.41": "Freight transport by road", "68.20": "Renting of own real estate", "70.22": "Business consulting", "82.99": "Other business support",
        "92.00": "Gambling and betting activities", "63.11": "Data processing and hosting", "47.91": "Retail via mail order or internet",
        "55.10": "Hotels", "10.11": "Processing and preserving of meat", "25.40": "Manufacture of weapons and ammunition",
        "46.14": "Agents in machinery & industrial equipment", "96.09": "Other personal service activities", "85.59": "Other education"}
SENSITIVE = {"92.00": "VERY_HIGH", "25.40": "VERY_HIGH", "46.48": "HIGH", "46.72": "HIGH", "64.99": "HIGH", "66.19": "MEDIUM", "68.20": "MEDIUM"}
LEGAL = "SA SAS SARL GMBH AG LTD BV NV SRL SPA SL LLC INC ASBL".split()
ACCOUNT_TYPES = {"CURRENT": "Current account", "SAVINGS": "Savings account", "JOINT": "Joint account", "BUSINESS": "Business account",
                 "TERM_DEPOSIT": "Term deposit", "ESCROW": "Escrow account"}
PRODUCT_TYPES = {"DEBIT_CARD": "Debit card", "CREDIT_CARD": "Credit card", "OVERDRAFT": "Overdraft facility", "LOAN": "Consumer loan",
                 "SEPA_PACKAGE": "SEPA payment package", "TRADE_FINANCE": "Trade finance", "ONLINE_BANKING": "Online banking"}
FIRST = "Camille Lucas Emma Hugo Léa Nathan Chloé Louis Inès Arthur Sofia Mateo Anna Jonas Marta Pierre Elena Thomas Nora Karim Yasmine Omar Laura Paul Irina Viktor Sven Maëlle Antoine Giulia Marco Aisha Hassan Mei Chen Aiko Kenji Carlos Lucia".split()
LAST = "Martin Bernard Dubois Thomas Robert Richard Petit Durand Leroy Moreau Simon Laurent Lefebvre Michel Garcia Fournier Roux Vincent Müller Schmidt Rossi Ferrari Jansen Peeters Silva Santos Novak Kowalski Andersson Haddad Benali Okafor Tanaka Wang Li Ivanov Petrov Dimitrov Costa Moreno".split()
ORG_A = "Atlas Boreal Cobalt Delta Equinox Falcon Gamma Helix Iris Juniper Kestrel Lumen Meridian Nimbus Orion Pioneer Quartz Riviera Solstice Tandem Umbra Vertex Willow Zenith".split()
ORG_B = "Trading Holdings Logistics Consulting Capital Industries Retail Energy Digital Partners Services Properties Foods Metals Travel Media".split()
STREETS = "rue de la Paix|avenue des Champs|boulevard Haussmann|rue Victor Hugo|place de la République|rue Nationale|chemin des Vignes|quai du Port|Hauptstrasse|Calle Mayor|Via Roma|Keizersgracht".split("|")
CITIES = {"FR": ["Paris", "Lyon", "Marseille", "Lille", "Bordeaux", "Nantes", "Strasbourg"], "DE": ["Berlin", "Munich", "Frankfurt"],
          "ES": ["Madrid", "Barcelona"], "IT": ["Milan", "Rome"], "NL": ["Amsterdam"], "BE": ["Brussels"], "LU": ["Luxembourg"],
          "GB": ["London"], "CH": ["Geneva", "Zurich"], "US": ["New York"], "AE": ["Dubai"], "HK": ["Hong Kong"], "SG": ["Singapore"],
          "TR": ["Istanbul"], "RU": ["Moscow"], "PA": ["Panama City"], "KY": ["George Town"], "CN": ["Shanghai"]}
IBAN_SPEC = {"FR": [("d", 23)], "DE": [("d", 18)], "ES": [("d", 20)], "IT": [("L", 1), ("d", 22)], "NL": [("L", 4), ("d", 10)],
             "BE": [("d", 12)], "LU": [("d", 3), ("A", 13)], "PT": [("d", 21)], "IE": [("L", 4), ("d", 14)], "AT": [("d", 16)],
             "GB": [("L", 4), ("d", 14)], "CH": [("d", 5), ("A", 12)]}
RETURN_REASONS = ["AC04", "AM04", "MS03", "AG01", "RR04"]
PURPOSES = ["SALA", "SUPP", "RENT", "GDDS", "SCVE", "TAXS", "INTC", "LOAN", "CHAR", "OTHR"]


def make_iban(cc, rng):
    if cc not in IBAN_SPEC:
        return None
    bban = ""
    for kind, n in IBAN_SPEC[cc]:
        pool = {"d": "0123456789", "L": "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "A": "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"}[kind]
        bban += "".join(rng.choice(pool) for _ in range(n))
    num = "".join(str(int(ch, 36)) for ch in bban + cc + "00")
    return f"{cc}{98 - int(num) % 97:02d}{bban}"


class Seeder:
    def __init__(self, conn, size):
        self.conn = conn
        self.n_party, self.n_tx = SIZES[size]
        self.rng = random.Random(20261201)
        self.today = date.today()
        self.msgs = []
        self.tag = f"SEED-{int(time.time()*1000) % 10**9}"

    # ---- transport
    def send(self, iface, records, table=None, label=""):
        for i in range(0, len(records), 250):
            chunk = records[i:i + 250]
            env = dict(header=dict(message_id=f"{self.tag}-{iface}-{table or label}-{i//250}", source_system="seed"), records=chunk)
            if table:
                env["table"] = table
            http, resp = inbound.process(self.conn, iface, env)
            self.msgs.append((iface, table or label, resp["status"], len(chunk)))
            if resp["status"] != "ACCEPTED":
                bad = [r for r in resp.get("results", []) if r["status"] != "ACCEPTED"][:3]
                raise RuntimeError(f"seed message rejected ({iface}/{table or label}): {resp.get('errors')} {bad}")

    def d(self, days_ago_min, days_ago_max):
        return str(self.today - timedelta(days=self.rng.randint(days_ago_min, days_ago_max)))

    # ---- reference
    def reference(self):
        r = self.rng
        S = self.send
        S("reference-data", [{"country_code": c} for c in COUNTRIES], "ref_country")
        S("reference-data", [{"currency_code": c} for c in CURRENCIES], "ref_currency")
        S("reference-data", [{"account_type_code": k, "description": v} for k, v in ACCOUNT_TYPES.items()], "ref_account_type")
        S("reference-data", [{"product_type_code": k, "description": v} for k, v in PRODUCT_TYPES.items()], "ref_product_type")
        S("reference-data", [{"mcc": k, "description": v} for k, v in MCC.items()], "ref_mcc")
        S("reference-data", [{"nace_code": k, "description": v} for k, v in NACE.items()], "ref_nace_code")
        S("reference-data", [{"legal_form_code": k} for k in LEGAL], "ref_legal_form")
        S("reference-data", [{"banknote_type": f"EUR_{v}", "currency_code": "EUR", "denomination_value": v} for v in (5, 10, 20, 50, 100, 200, 500)]
          + [{"banknote_type": f"USD_{v}", "currency_code": "USD", "denomination_value": v} for v in (1, 5, 10, 20, 50, 100)], "ref_banknote")
        S("reference-data", [{"country_code": c, "currency_code": cur} for c, cur in COUNTRY_CCY.items()], "ref_country_currency")
        S("reference-data", [{"country_code": c, "country_risk_level": v[0], "high_very_high_flag": v[1], "tax_haven_flag": v[2],
                              "prohibited_embargoed_flag": v[3]} for c, v in RISK.items()], "ref_country_risk")
        S("reference-data", [{"country_code": c, "sensitivity_level": "HIGH" if RISK[c][1] else "LOW" if RISK[c][0] == "LOW" else "MEDIUM"}
                             for c in RISK], "ref_country_sensitivity")
        S("reference-data", [{"country_code": "RU", "sanctions_regime": "EU-RU", "corridor_flag": 1, "circumvention_whitelist_flag": 0},
                             {"country_code": "TR", "sanctions_regime": "EU-RU", "corridor_flag": 1, "circumvention_whitelist_flag": 0},
                             {"country_code": "AE", "sanctions_regime": "EU-RU", "corridor_flag": 1, "circumvention_whitelist_flag": 0},
                             {"country_code": "HK", "sanctions_regime": "EU-RU", "corridor_flag": 1, "circumvention_whitelist_flag": 1},
                             {"country_code": "IR", "sanctions_regime": "OFAC-IR", "corridor_flag": 0, "circumvention_whitelist_flag": 0},
                             {"country_code": "KP", "sanctions_regime": "UN-DPRK", "corridor_flag": 0, "circumvention_whitelist_flag": 0}],
          "ref_corridor_country")
        S("reference-data", [{"country_code": c, "currency_code": cur, "threshold_amount": a} for c, cur, a in
                             [("FR", "EUR", 10000), ("DE", "EUR", 10000), ("ES", "EUR", 1000), ("US", "USD", 10000), ("GB", "GBP", 10000), ("CH", "CHF", 15000)]],
          "ref_reporting_threshold")
        S("reference-data", [{"keyword": k, "keyword_category": c} for k, c in
                             [("gift", "GENERIC"), ("loan repayment", "GENERIC"), ("bitcoin", "CRYPTO"), ("usdt", "CRYPTO"), ("casino", "GAMBLING"),
                              ("consulting fee", "TBML"), ("invoice 0", "TBML"), ("dual use", "SANCTIONS"), ("donation", "TERRORISM_FINANCING"),
                              ("cash deposit", "STRUCTURING"), ("commission", "CORRUPTION")]], "ref_risk_keyword")
        S("reference-data", [{"nace_code": k, "sector_sensitivity": v} for k, v in SENSITIVE.items()], "ref_sensitive_sector")
        cities = ["Paris", "Lyon", "Lille", "Marseille", "Bordeaux", "Brussels", "Luxembourg", "Geneva"]
        S("reference-data", [{"branch_id": f"BR{i+1:03d}", "branch_name": f"Agence {c} {'Centre' if i < 8 else 'Nord'}"} for i, c in enumerate(cities)], "branch")
        S("reference-data", [{"terminal_id": f"ATM{i+1:04d}", "terminal_type": r.choice(["ATM", "CASH_DEPOSIT_MACHINE", "BRANCH_TELLER"]),
                              "terminal_name": f"Terminal {i+1}", "parent_branch_id": f"BR{r.randint(1,8):03d}", "country_code": "FR",
                              "city": r.choice(CITIES["FR"]), "zip_code": f"{r.randint(1000, 95999):05d}",
                              "terminal_address": f"{r.randint(1,120)} {r.choice(STREETS[:6])}"} for i in range(24)], "cash_terminal")
        names = ["EU Consolidated Sanctions (fictional)", "OFAC SDN (fictional)", "PEP France (fictional)", "Internal Watchlist (fictional)"]
        src = ["GFS", "GFS", "OneKYC", "Regliss"]
        lists = []
        for i, (n, s) in enumerate(zip(names, src)):
            ents = []
            for j in range(14):
                person = j % 2 == 0
                nm = f"{r.choice(FIRST)} {r.choice(LAST)}" if person else f"{r.choice(ORG_A)} {r.choice(ORG_B)} {r.choice(['Ltd', 'FZE', 'LLC'])}"
                ents.append({"entity_name": nm + " [synthetic]", "identifier": f"ID-{i+1}-{j+1:04d}", "effective_date": self.d(30, 900),
                             "status": "ACTIVE" if r.random() > 0.1 else "INACTIVE"})
            lists.append({"list_id": f"LST-{i+1:02d}", "list_name": n, "source": s, "effective_date": self.d(10, 200), "status": "ACTIVE", "entries": ents})
        S("compliance-list", lists)

    # ---- parties
    def parties(self):
        r = self.rng
        rnames = r.sample([x for x in FIRST if x.isascii()], 12)
        rms = [dict(rm_id=f"RM{i+1:03d}", rm_uid=f"u{r.randint(100000, 999999)}", rm_email=f"{n.lower()}.rm{i+1}@example-bank.test") for i, n in enumerate(rnames)]
        self.pending_rels = {}
        persons, orgs = [], []
        n_org = max(6, int(self.n_party * 0.25))
        n_per = self.n_party - n_org
        self.person_ids, self.org_ids, self.party_country = [], [], {}
        for i in range(n_per):
            pid = f"P{i+1:06d}"
            cc = r.choices(["FR", "DE", "ES", "IT", "BE", "LU", "GB", "CH", "MA", "TR", "RU", "AE"], [62, 6, 4, 4, 4, 2, 3, 3, 4, 3, 2, 3])[0]
            self.party_country[pid] = cc
            fn, ln = r.choice(FIRST), r.choice(LAST)
            age = r.randint(19, 86)
            rating = r.choices(["LOW", "MEDIUM", "HIGH", "VERY_HIGH"], [58, 28, 11, 3])[0]
            if RISK.get(cc, ("LOW",))[0] in ("HIGH", "VERY_HIGH"):
                rating = "HIGH"
            persons.append(self._party_rec(pid, f"{fn} {ln}", cc, rating, rms, {
                "person": dict(first_name=fn, last_name=ln, customer_type=r.choices(["PERSON", "PROFESSIONAL-SELF EMPLOYED"], [90, 10])[0], nationality_code=cc, birth_date=str(self.today - timedelta(days=age * 365 + r.randint(0, 364))),
                               revenues=round(r.lognormvariate(10.2, 0.6), 2),
                               job_title=r.choice(["Engineer", "Teacher", "Nurse", "Consultant", "Retired", "Shop owner", "Lawyer", "Student", "Driver", "Accountant", "Politician"]))}))
            self.person_ids.append(pid)
        self.send("party", persons, label="persons")
        for i in range(n_org):
            pid = f"O{i+1:06d}"
            cc = r.choices(["FR", "DE", "ES", "IT", "NL", "LU", "GB", "CH", "AE", "HK", "PA", "CY"], [60, 6, 4, 4, 4, 4, 4, 4, 4, 2, 2, 2])[0]
            self.party_country[pid] = cc
            nm = f"{r.choice(ORG_A)} {r.choice(ORG_B)}"
            lf = r.choice(LEGAL)
            rating = r.choices(["LOW", "MEDIUM", "HIGH", "VERY_HIGH"], [38, 38, 20, 4])[0]
            nace = r.choice(list(NACE))
            ubos = r.sample(self.person_ids, r.randint(1, 2))
            # party_relationship is keyed (party, account, relation_type) and needs an account: sent after accounts exist
            self.pending_rels[pid] = dict(ubos=ubos, shareholder=r.choice(self.person_ids) if r.random() < 0.5 else None)
            orgs.append(self._party_rec(pid, f"{nm} {lf}", cc, rating, rms, {
                "organization": dict(legal_name=f"{nm} {lf}", legal_form_code=lf, legal_status="ACTIVE", incorporation_date=self.d(400, 9000),
                                     incorporation_country_code=cc, exchange_listing_status=r.choice(["UNLISTED", "UNLISTED", "LISTED"]),
                                     turnover=round(r.lognormvariate(14.5, 1.3), 2), business_group_name=f"{nm} Group" if r.random() < 0.3 else None,
                                     organization_purpose=NACE[nace], assets_under_management_flag=int(r.random() < 0.1), rmpm_id=f"RMPM{r.randint(1, 12):04d}", country_of_business_code=cc, primary_site=f"{r.randint(1,200)} {r.choice(STREETS)}",
                                     secondary_sites=[{"city": r.choice(CITIES.get(cc, ["—"]))}] if r.random() < 0.3 else None,
                                     non_profit_flag=int(r.random() < 0.05), nace_code=nace,
                                     activity_sector=NACE[nace])}))
            self.org_ids.append(pid)
        self.send("party", orgs, label="orgs")

    def _party_rec(self, pid, name, cc, rating, rms, extra):
        ptype = "PERSON" if "person" in extra else "ORGANIZATION"
        r = self.rng
        city = r.choice(CITIES.get(cc, ["Capital"]))
        old = self.d(500, 1400)
        kyc = []
        if r.random() < 0.5:
            kyc.append(dict(effective_date=old, kyc_status="COMPLETE", customer_risk_rating="MEDIUM" if rating == "HIGH" else rating,
                            
                            pep_flag=0, KYC_segment="RETAIL" if ptype == "PERSON" else "SME", last_kyc_review_date=old, address_index=0))
        pep = int(ptype == "PERSON" and r.random() < 0.03)
        kyc.append(dict(effective_date=self.d(5, 400), kyc_status=r.choices(["COMPLETE", "IN_REVIEW", "EXPIRED"], [85, 8, 7])[0],
                        customer_risk_rating=rating, pep_flag=pep,
                        adverse_info_flag=int(rating in ("HIGH", "VERY_HIGH") and r.random() < 0.3),
                        csr_flag=int(r.random() < 0.05), last_kyc_review_date=self.d(5, 300), address_index=0,
                        KYC_segment=(r.choices(["RETAIL", "PRIVATE"], [90, 10])[0] if ptype == "PERSON" else r.choices(["SME", "CORPORATE"], [75, 25])[0]),
                        customer_acquisition_date=self.d(300, 5000)))
        slug = name.lower().replace(" ", ".").replace("é", "e").replace("è", "e").replace("ë", "e").replace("ï", "i").replace("ü", "u").replace("ö", "o").replace("è", "e")
        slug = "".join(ch for ch in slug if ch.isascii())
        rm = r.choice(rms)
        rec = dict(party_id=pid, party_full_name=name, relationship_managers=[rm], client_local_registration_number=f"{cc}-{r.randint(10**8, 10**9-1)}",
                   tax_number=f"TX{r.randint(10**9, 10**10-1)}", new_customer_flag=int(r.random() < 0.08),
                   addresses=[dict(street=f"{r.randint(1, 180)} {r.choice(STREETS)}", zip_code=f"{r.randint(1000, 98999)}", city=city, country_code=cc)],
                   contacts=[dict(email=f"{slug}.{pid.lower()}@example.test", phone=f"+{r.randint(30, 49)}{r.randint(10**8, 10**9-1)}")],
                   kyc=kyc)
        rec.update(extra)
        return rec

    # ---- accounts
    def accounts(self):
        r = self.rng
        recs = []
        self.accounts_by_party, self.account_ccy, self.account_status = {}, {}, {}
        n = 0
        for pid in self.person_ids + self.org_ids:
            is_org = pid.startswith("O")
            for _ in range(r.choices([1, 2, 3], [60, 30, 10])[0] if not is_org else r.choices([1, 2, 3, 4], [30, 40, 20, 10])[0]):
                n += 1
                aid = f"ACC{n:07d}"
                cc = self.party_country[pid]
                ccy = "EUR" if r.random() < 0.9 else r.choice(["USD", "GBP", "CHF"])
                status = r.choices(["ACTIVE", "DORMANT", "BLOCKED", "CLOSED"], [86, 6, 2, 6])[0]
                opened = self.d(200, 5500)
                a = dict(account_id=aid, account_number=f"{r.randint(10**9, 10**10-1)}", account_currency=ccy,
                         account_type=("BUSINESS" if is_org else r.choices(["CURRENT", "SAVINGS", "JOINT", "TERM_DEPOSIT"], [65, 20, 10, 5])[0]),
                         account_status=status, open_date=opened,
                         closed_date=str(date.fromisoformat(opened) + timedelta(days=r.randint(60, 150))) if status == "CLOSED" else None,
                         main_account_holder_party_id=pid,
                         products=[dict(product_id=f"PRD{n:07d}-{k}", product_type_code=t) for k, t in
                                   enumerate(r.sample(list(PRODUCT_TYPES), r.randint(1, 2)))])
                if status == "CLOSED" and date.fromisoformat(a["closed_date"]) > self.today:
                    a["closed_date"] = str(self.today - timedelta(days=3))
                    if a["open_date"] > a["closed_date"]:
                        a["open_date"] = str(self.today - timedelta(days=400))
                recs.append(a)
                self.accounts_by_party.setdefault(pid, []).append(aid)
                self.account_ccy[aid] = ccy
                self.account_status[aid] = (status, a["open_date"], a["closed_date"])
        self.send("account", recs)
        self.all_accounts = [a["account_id"] for a in recs]
        self.active_accounts = [a["account_id"] for a in recs if a["account_status"] == "ACTIVE"]
        self.acc_holder = {a["account_id"]: a["main_account_holder_party_id"] for a in recs}
        # IBANs are carried on counterparties, own accounts get account_number only

    # ---- party relationships (need accounts: PK is party_id + account_id + relation_type)
    def relationships(self):
        r = self.rng
        recs = []
        for pid, info in self.pending_rels.items():
            accs = self.accounts_by_party.get(pid, [])
            if not accs:
                continue
            rels = []
            for k, u in enumerate(info["ubos"]):
                a = accs[min(k, len(accs) - 1)]
                if any(x["account_id"] == a and x["relation_type"] == "UBO" for x in rels):
                    continue  # model PK allows one UBO per (party, account)
                rels.append(dict(account_id=a, relation_type="UBO", party_to_party_id=u, ownership_percentage=round(r.uniform(10, 60), 2),
                                 start_date=self.d(300, 3000), status="ACTIVE"))
            rels.append(dict(account_id=accs[0], relation_type="EXECUTIVE_DIRECTOR", party_to_party_id=info["ubos"][0], start_date=self.d(300, 3000), status="ACTIVE"))
            if info["shareholder"]:
                rels.append(dict(account_id=accs[0], relation_type="SHAREHODLER", party_to_party_id=info["shareholder"], ownership_percentage=round(r.uniform(1, 9), 2),
                                 start_date=self.d(100, 2000), end_date=self.d(1, 90) if r.random() < 0.2 else None, status="ACTIVE"))
            recs.append(dict(party_id=pid, relationships=rels))
        self.send("party", recs, label="relationships")

    # ---- counterparties
    def counterparties(self):
        r = self.rng
        n = max(30, int(self.n_party * 0.8))
        self.cp = {"bank": [], "company": [], "person": [], "merchant": [], "hr": []}
        recs = []
        for i in range(n):
            kind = r.choices(["company", "person", "merchant", "bank"], [38, 30, 22, 10])[0]
            hr = kind in ("company", "person") and r.random() < 0.14
            cc = r.choice(HIGH_RISK) if hr else r.choices(["FR", "DE", "ES", "IT", "NL", "BE", "GB", "CH", "US", "CN", "AE", "HK", "TR", "SG", "LU"],
                                                           [40, 8, 6, 6, 4, 4, 5, 4, 5, 4, 3, 2, 2, 2, 3])[0]
            cid = f"CP{i+1:06d}"
            if kind == "person":
                name = f"{r.choice(FIRST)} {r.choice(LAST)}"
            elif kind == "bank":
                name = f"{r.choice(ORG_A)} {r.choice(['Bank', 'Banque', 'Bancorp'])} {cc}"
            elif kind == "merchant":
                name = f"{r.choice(ORG_A)} {r.choice(['Market', 'Store', 'Café', 'Shop', 'Express', 'Travel'])}"
            else:
                name = f"{r.choice(ORG_A)} {r.choice(ORG_B)} {r.choice(LEGAL)}"
            bic = f"{''.join(r.choice('ABCDEFGHIJKLMNOPQRSTUVWXYZ') for _ in range(4))}{cc}{r.choice(['PP', '22', 'XX', '2L'])}"
            iban = make_iban(cc, r) if kind != "merchant" else None
            rec = dict(counterparty_id=cid, name=name, address=f"{r.randint(1, 150)} {r.choice(STREETS)}, {r.choice(CITIES.get(cc, ['Capital']))}",
                       country_code=cc, bank_name=f"{r.choice(ORG_A)} Bank {cc}", bank_bic_or_code=bic, bank_country=cc, account_iban=iban,
                       account_number=None if iban else f"{r.randint(10**9, 10**11)}",
                       merchant_category_code=r.choice(["5411", "5812", "5311", "4511", "7011", "5732", "5999", "7995", "5967", "6051"]) if kind == "merchant" else None,
                       date_of_birth=str(self.today - timedelta(days=r.randint(20 * 365, 80 * 365))) if kind == "person" else None)
            if kind in ("company", "bank") and r.random() < 0.7:
                rec["lei"] = "".join(r.choice("0123456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(20))
            if r.random() < 0.25:
                rec.update(intermediary_bank_name="Meridian Correspondent Bank", intermediary_bank_bic="MRDNUS33XXX", intermediary_bank_country="US",
                           intermediary_bank_address="1 Wall St, New York")
            if kind in ("company", "merchant") and r.random() < 0.65:
                shell = int(hr and r.random() < 0.4 or r.random() < 0.04)
                nace = r.choice(list(NACE))
                rec["external_profile"] = dict(
                    external_id=f"EXT-{r.randint(10**6, 10**7)}", local_registration_number=f"{cc}{r.randint(10**7, 10**8)}", status="ACTIVE" if r.random() > 0.08 else "DISSOLVED",
                    creation_date=self.d(200, 9000), business_sector=NACE[nace], organization_purpose=NACE[nace], country_of_business=cc,
                    legal_form_code=r.choice(LEGAL), nace_code=nace, turnover=round(r.lognormvariate(13.5, 1.5), 2),
                    branches=[{"city": r.choice(CITIES.get(cc, ["Capital"])), "country": cc}], financial_statements=[{"year": 2025, "revenue": round(r.lognormvariate(13, 1.4)), "net_income": round(r.gauss(50000, 90000))}],
                    auditors=[{"name": f"{r.choice(ORG_A)} Audit"}] if r.random() < 0.6 else [], shell_company_flag=shell,
                    adverse_news="Media reports on alleged invoice irregularities." if (hr and r.random() < 0.3) else None,
                    web_page=f"https://www.{name.split()[0].lower()}.example" if r.random() < 0.5 else None, business_role=r.choice(["SUPPLIER", "CUSTOMER", "SERVICE_PROVIDER"]),
                    shared_address_indicator=int(shell and r.random() < 0.7), pep_register_match=int(r.random() < 0.03), ubo_register_match=int(r.random() < 0.7))
                rec["related_persons"] = [dict(role="UBO", person_name=f"{r.choice(FIRST)} {r.choice(LAST)}", ownership_percentage=round(r.uniform(25, 100), 2), pep_flag=int(r.random() < 0.05)),
                                          dict(role="EXECUTIVE_DIRECTOR", person_name=f"{r.choice(FIRST)} {r.choice(LAST)}", pep_flag=0)]
            recs.append(rec)
            self.cp[kind].append(cid)
            if hr:
                self.cp["hr"].append(cid)
        self.send("counterparty", recs)
        self.cp_country = {x["counterparty_id"]: x["country_code"] for x in recs}
        self.cp_has_iban = {x["counterparty_id"]: bool(x["account_iban"]) for x in recs}

    # ---- transactions + alerts
    def transactions(self):
        r = self.rng
        txs, self.tx_party, self.tx_info = [], {}, {}
        seq = [0]
        sess = {}

        def acc_for(pid=None):
            if pid:
                a = [x for x in self.accounts_by_party.get(pid, []) if self.account_status[x][0] == "ACTIVE"]
                return r.choice(a) if a else None
            return r.choice(self.active_accounts)

        def when(aid, lo=1, hi=520):
            _, opened, closed = self.account_status[aid]
            lim = min(hi, (self.today - date.fromisoformat(opened)).days - 1)
            if lim <= lo:
                return str(self.today - timedelta(days=lo))
            return str(self.today - timedelta(days=r.randint(lo, lim)))

        def base(aid, kind, d=None, amount=None, ccy=None, direction=None, status="BOOKED"):
            seq[0] += 1
            ccy = ccy or self.account_ccy[aid]
            amt = amount if amount is not None else round(min(r.lognormvariate(4.6, 1.1), 40000), 2)
            eur = round(amt * FX_TO_EUR[ccy], 2) if ccy != "EUR" else amt
            t = dict(transaction_id=f"TX{seq[0]:08d}", account_id=aid, execution_date=d or when(aid),
                     execution_time=f"{r.randint(0, 23):02d}:{r.randint(0, 59):02d}:{r.randint(0, 59):02d}",
                     direction=direction or r.choice("DC"), amount_eur=eur, amount_original=amt, currency_code=ccy,
                     branch_id=f"BR{r.randint(1, 8):03d}" if kind in ("cash", "cheque") else None, payment_source_system=r.choice(["SEPA-HUB", "SWIFT-GW", "CARD-SW", "CORE"]),
                     source_system="CORE")
            self.tx_party[t["transaction_id"]] = self.acc_holder[aid]
            self.tx_info[t["transaction_id"]] = (aid, eur, kind, status)
            return t

        def session_for(pid, ip_country="FR"):
            key = (pid, ip_country)
            if key not in sess or r.random() < 0.15:
                sess[key] = f"SES{len(sess)+1:07d}"
                return sess[key], True
            return sess[key], False

        mix = r.choices(["sepa", "card", "cash", "swift", "cheque", "dd", "crypto", "fee"], [34, 25, 11, 9, 4, 7, 3, 7], k=self.n_tx)
        for kind in mix:
            aid = acc_for()
            ccy_acct = self.account_ccy[aid]
            status = r.choices(["BOOKED", "PENDING", "REJECTED", "RETURNED"], [95.5, 1.5, 1.5, 1.5])[0]
            if kind == "sepa":
                t = base(aid, kind, ccy="EUR", status=status)
                cp = r.choice([c for c in self.cp["company"] + self.cp["person"] if self.cp_has_iban[c] and self.cp_country[c] not in HIGH_RISK] or self.cp["person"])
                t.update(operation_subtype="TRANSFER", transaction_type_code="SCT" if t["direction"] == "D" else "SCTR", transaction_type_name="SEPA credit transfer",
                         channel=r.choice(["SEPA", "ONLINE", "MOBILE"]), counterparty_id=cp, purpose_code=r.choice(PURPOSES),
                         remittance_information_client=r.choice(["Invoice payment", "Rent", "Salary", "Family support", "Consulting fee", "Loan repayment", "Gift"]), message_type="pain.001")
                t["counterparties"] = [dict(role="BENEFICIARY" if t["direction"] == "D" else "ORIGINATOR", counterparty_id=cp)]
                if t["channel"] in ("ONLINE", "MOBILE"):
                    sid, _ = session_for(self.acc_holder[aid])
                    t["digital_forensics"] = dict(session_id=sid, ip_address=f"203.0.113.{int(sid[3:]) % 250 + 1}", device_id=f"DEV-{sid[3:]}",
                                                  ip_geolocation="Paris, FR")
            elif kind == "card":
                t = base(aid, kind, direction="D", amount=round(min(r.lognormvariate(3.4, 1.0), 4000), 2), status=status)
                mcp = r.choice(self.cp["merchant"]) if self.cp["merchant"] else None
                mcc = r.choice(["5411", "5812", "5541", "5311", "4111", "4511", "7011", "5732", "5999"])
                ecom = r.random() < 0.35
                t.update(operation_subtype="CARD_PAYMENT", transaction_type_code="CARD", transaction_type_name="Card payment", channel="CARD_ECOM" if ecom else "CARD_POS",
                         counterparty_id=mcp, remittance_information_client="Card payment")
                t["card"] = dict(card_id=f"CRD{r.randint(10**9, 10**10-1)}", merchant_name=f"{r.choice(ORG_A)} {r.choice(['Market', 'Shop', 'Café'])}", merchant_category_code=mcc,
                                 merchant_country=r.choices(["FR", "DE", "ES", "GB", "US"], [75, 8, 6, 5, 6])[0], cardholder_country="FR", processing_code="000000",
                                 merchant_trustability=r.choice(["TRUSTED", "UNKNOWN"]), monext_blacklist=0, bai_tti="CARD")
            elif kind == "cash":
                dep = r.random() < 0.45
                amt = round(r.choice([20, 40, 60, 100, 150, 200, 300, 500, 800, 1200, 2500]) * (1 if not dep else r.choice([1, 1, 2, 5])), 2)
                t = base(aid, kind, direction="C" if dep else "D", amount=amt, ccy="EUR" if ccy_acct == "EUR" else ccy_acct, status="BOOKED")
                term = f"ATM{r.randint(1, 24):04d}"
                t.update(operation_subtype="CASH_DEPOSIT" if dep else "CASH_WITHDRAWAL", transaction_type_code="CASH", transaction_type_name="Cash operation",
                         channel=r.choice(["ATM", "BRANCH"]), remittance_information_client="Cash " + ("deposit" if dep else "withdrawal"))
                t["cash"] = dict(cash_indicator=1, terminal_id=term, banknote_type="EUR_50" if t["currency_code"] == "EUR" else None)
            elif kind == "swift":
                ccy = r.choice(["USD", "GBP", "CHF", "EUR"])
                cp = r.choice(self.cp["hr"] if (self.cp["hr"] and r.random() < 0.25) else self.cp["company"] or self.cp["person"])
                t = base(aid, kind, ccy=ccy, amount=round(r.lognormvariate(8.8, 1.0), 2), status=status)
                t.update(operation_subtype="TRANSFER", transaction_type_code="MT103", transaction_type_name="Cross-border wire", channel="SWIFT", counterparty_id=cp,
                         purpose_code=r.choice(PURPOSES), remittance_information_client=r.choice(["Invoice 2026-114", "Goods supply", "Consulting fee", "Commission", "Machinery"]),
                         message_type=r.choice(["MT103", "pacs.008"]), bank_operation_code="CRED")
                t["counterparties"] = [dict(role="BENEFICIARY" if t["direction"] == "D" else "ORIGINATOR", counterparty_id=cp)]
                if self.cp["bank"]:
                    t["counterparties"].append(dict(role="INTERMEDIARY_BANK", counterparty_id=r.choice(self.cp["bank"])))
                if r.random() < 0.15 and self.cp["company"]:
                    t["counterparties"].append(dict(role="ULTIMATE_BENEFICIARY", counterparty_id=r.choice(self.cp["company"])))
            elif kind == "cheque":
                t = base(aid, kind, direction="C", amount=round(r.lognormvariate(6.3, 1.0), 2), ccy="EUR", status=status)
                t.update(operation_subtype="CHEQUE", transaction_type_code="CHQ", transaction_type_name="Cheque deposit", channel="BRANCH", remittance_information_client="Cheque deposit")
                t["cheque"] = dict(check_indicator=1)
            elif kind == "dd":
                t = base(aid, kind, direction="D", amount=round(r.lognormvariate(4.2, 0.7), 2), ccy="EUR", status=status)
                cp = r.choice(self.cp["company"] or self.cp["merchant"])
                t.update(operation_subtype="DIRECT_DEBIT", transaction_type_code="SDD", transaction_type_name="SEPA direct debit", channel="SEPA", counterparty_id=cp,
                         remittance_information_client="Subscription", purpose_code="SUPP")
            elif kind == "crypto":
                t = base(aid, kind, direction="D", amount=round(r.lognormvariate(6.8, 1.0), 2), ccy="EUR", status="BOOKED")
                t.update(operation_subtype="CRYPTO", transaction_type_code="CRYPTO", transaction_type_name="Crypto exchange transfer", channel="CRYPTO", remittance_information_client="Bitcoin purchase")
                t["wallet"] = dict(wallet_address="bc1q" + "".join(r.choice("0123456789abcdefghjkmnpqrstuvwxyz") for _ in range(38)), hosted_indicator=int(r.random() < 0.8))
            else:
                t = base(aid, kind, direction="D", amount=round(r.uniform(1, 25), 2), ccy="EUR", status="BOOKED")
                t.update(operation_subtype="FEE", transaction_type_code="FEE", transaction_type_name="Account fee", channel=None, remittance_information_client="Monthly fee")
            txs.append(t)
        self.alerts_pending = []
        # --- scenario: structuring (several cash deposits just under 10k)
        for pid in r.sample(self.person_ids, max(2, self.n_party // 18)):
            aid = acc_for(pid)
            if not aid:
                continue
            d0 = self.today - timedelta(days=r.randint(8, 200))
            tids = []
            for k in range(r.randint(4, 6)):
                t = base(aid, "cash", d=str(d0 + timedelta(days=k)), direction="C", amount=round(r.uniform(9000, 9900), 2), ccy="EUR")
                t.update(operation_subtype="CASH_DEPOSIT", transaction_type_code="CASH", transaction_type_name="Cash operation", channel="BRANCH",
                         remittance_information_client="Cash deposit", cash=dict(cash_indicator=1, terminal_id=f"ATM{r.randint(1, 24):04d}", banknote_type="EUR_50"))
                if self.account_status[aid][1] > t["execution_date"]:
                    t["execution_date"] = str(self.today - timedelta(days=2))
                txs.append(t)
                tids.append(t["transaction_id"])
            self.alerts_pending.append((pid, tids, "Possible structuring: repeated cash deposits just below the reporting threshold.", None))
        # --- scenario: high-risk-country wires
        for pid in r.sample(self.org_ids, max(2, len(self.org_ids) // 5)):
            aid = acc_for(pid)
            if not aid or not self.cp["hr"]:
                continue
            tids = []
            for k in range(r.randint(1, 3)):
                cp = r.choice(self.cp["hr"])
                t = base(aid, "swift", direction="D", ccy="USD", amount=round(r.uniform(50000, 400000), 2))
                t.update(operation_subtype="TRANSFER", transaction_type_code="MT103", transaction_type_name="Cross-border wire", channel="SWIFT", counterparty_id=cp,
                         purpose_code="GDDS", remittance_information_client="Dual use goods invoice", message_type="MT103", bank_operation_code="CRED",
                         counterparties=[dict(role="BENEFICIARY", counterparty_id=cp)])
                txs.append(t)
                tids.append(t["transaction_id"])
            self.alerts_pending.append((pid, tids, "Large wire(s) to high-risk jurisdiction; sector sensitivity and keyword hit ('dual use').", None))
        # --- scenario: card fraud (ecom burst, new device, foreign IP)
        fraud = []
        for pid in r.sample(self.person_ids, max(2, self.n_party // 25)):
            aid = acc_for(pid)
            if not aid:
                continue
            sid = f"SESF{len(fraud)+1:06d}"
            tids = []
            for k in range(r.randint(3, 6)):
                t = base(aid, "card", d=str(self.today - timedelta(days=r.randint(1, 20))), direction="D", amount=round(r.uniform(150, 900), 2), ccy="EUR")
                t.update(operation_subtype="CARD_PAYMENT", transaction_type_code="CARD", transaction_type_name="Card payment", channel="CARD_ECOM", remittance_information_client="Online purchase",
                         card=dict(card_id=f"CRD{r.randint(10**9, 10**10-1)}", merchant_name="Quick Gift Cards Ltd", merchant_category_code="6051", merchant_country="CY",
                                   cardholder_country="FR", merchant_trustability="UNKNOWN", monext_blacklist=int(r.random() < 0.3)),
                         digital_forensics=dict(session_id=sid, ip_address=f"198.51.100.{r.randint(1, 254)}", device_id="DEV-NEW-" + sid, vpn="COMMERCIAL_VPN", ip_geolocation="Kyiv, UA",
                                                **({"device_session": dict(session_id=sid, ip_address="198.51.100.7", device_id="DEV-NEW-" + sid, vpn="COMMERCIAL_VPN")} if k == 0 else {})))
                if self.account_status[aid][1] > t["execution_date"]:
                    t["execution_date"] = str(self.today - timedelta(days=2))
                txs.append(t)
                tids.append(t["transaction_id"])
            self.alerts_pending.append((pid, tids, "Card-not-present burst from a new device / VPN; mule-like merchant.", aid))
        # a device session must be created by the first transaction that references it
        txs.sort(key=lambda x: x["transaction_id"])
        seen = set()
        for t in txs:
            df = t.get("digital_forensics")
            if not df:
                continue
            ds = df.get("device_session")
            sid = ds["session_id"] if ds else df.get("session_id")
            if sid in seen:
                df.pop("device_session", None)
                df["session_id"] = sid
            elif not ds:
                df["device_session"] = dict(session_id=sid, ip_address=df.get("ip_address"), device_id=df.get("device_id"))
                df.pop("session_id", None)
            seen.add(sid)
        self.send("transaction", txs)
        self.n_txs = len(txs)
        self.txs = txs

    def alerts(self):
        r = self.rng
        recs = []
        n = 0
        # random large transactions -> alerts
        big = sorted(self.tx_info.items(), key=lambda kv: -kv[1][1])[:max(3, self.n_tx // 60)]
        for tid, (aid, eur, kind, _st) in big:
            self.alerts_pending.append((self.acc_holder[aid], [tid], f"Unusual {kind} amount of EUR {eur:,.0f} versus declared activity.", None))
        for pid, tids, comment, fraud_acc in self.alerts_pending:
            n += 1
            status = r.choices(["OPEN", "IN_REVIEW", "ESCALATED", "CLOSED"], [30, 25, 10, 35])[0]
            rec = dict(alert_id=f"ALT{n:06d}", party_id=pid, status=status, comments=comment, fsi_flag=int(r.random() < 0.08),
                       rejected_payment_flag=int(r.random() < 0.1), transaction_ids=tids,
                       rfi_data="RFI sent to client; awaiting supporting documents." if r.random() < 0.2 else None)
            if status == "CLOSED":
                rec["alert_closure_status"] = r.choices(["FALSE_POSITIVE", "TRUE_POSITIVE", "SAR_FILED", "NO_ACTION"], [45, 20, 20, 15])[0]
            if fraud_acc:
                rec["fraud_signals"] = [dict(account_id=fraud_acc, fraud_score=round(r.uniform(0.6, 0.99), 4),
                                             fraud_alert_closure_status=r.choice(["UNDER_INVESTIGATION", "CONFIRMED_FRAUD"]) if status == "CLOSED" else "UNDER_INVESTIGATION",
                                             fraudster_list=[{"name": "Quick Gift Cards Ltd", "type": "merchant"}])]
            recs.append(rec)
        self.send("alert", recs)
        self.n_alerts = len(recs)


def run(conn, size="medium"):
    t0 = time.perf_counter()
    s = Seeder(conn, size)
    s.reference()
    s.parties()
    s.accounts()
    s.relationships()
    s.counterparties()
    s.transactions()
    s.alerts()
    conn.execute("PRAGMA optimize")
    return dict(size=size, seconds=round(time.perf_counter() - t0, 1), messages=len(s.msgs), counts={k: v for k, v in db.table_counts(conn).items() if v})
