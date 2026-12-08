"""TFT Coach - recuperation des donnees live (MetaTFT) pour la version .exe.

Telecharge les donnees du set en cours (champions, objets, types, compos,
placements) et les convertit au format utilise par l'appli.
Garde une copie en cache pour fonctionner hors ligne.
"""
import json
import os
import re
import time
import urllib.request

LOOKUPS = "https://data.metatft.com/lookups/TFTSet19_latest_fr_fr.json"
COMPS = "https://api-hc.metatft.com/tft-comps-api/comps_data?queue=1100"
STATS = ("https://api-hc.metatft.com/tft-comps-api/comps_stats?queue=1100&patch=current&days=3"
         "&rank=CHALLENGER,DIAMOND,EMERALD,GRANDMASTER,MASTER,PLATINUM&permit_filter_adjustment=true")
POSITIONS = "https://api-hc.metatft.com/tft-stat-api/positions"
UNIT_ITEMS = "https://api-hc.metatft.com/tft-comps-api/unit_items_processed"
AUG_TIERS = "https://api-hc.metatft.com/tft-stat-api/augments_tiers"

# noms utilises par l'appli (portraits, couts)
NAME_FIX = {"K'Santé": "K'Sante", "Séraphine": "Seraphine", "Zoé": "Zoe"}

CACHE_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "TFTCoach")
CACHE_FILE = os.path.join(CACHE_DIR, "live_cache.json")


def fetch_json(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 TFTCoach/1.0",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


# ---------------------------------------------------------------- infobulles
def nf(v):
    r = round(v * 100) / 100
    s = ("%g" % r) if r != int(r) else str(int(r))
    return s.replace(".", ",")


def cv_val(cv, row, col, is_unit):
    a = (cv or {}).get(row)
    if not a:
        return None
    if col is not None:
        best = None
        for x, y in a:
            if x <= col:
                best = y
        return a[-1][1] if best is None else best
    if is_unit:
        by = {x: y for x, y in a}
        if all(k in by for k in (1, 2, 3)) and not (by[1] == by[2] == by[3]):
            return [by[1], by[2], by[3]]
    for x, y in a:
        if x == 1:
            return y
    return a[-1][1]


ICON = [("critchance", "chance de coup critique"), ("critdamage", "dégâts critiques"),
        ("attackspeed", "vitesse d'attaque"), ("as", "vitesse d'attaque"), ("ad", "dégâts d'attaque"),
        ("ap", "puissance"), ("health", "PV"), ("armor", "armure"), ("mr", "résistance magique"),
        ("mana", "mana"), ("damageamp", "amplification des dégâts"), ("durability", "durabilité"),
        ("omnivamp", "omnivampirisme"), ("shield", "bouclier")]


def icon_lbl(ic):
    if not ic:
        return ""
    l = ic.lower().replace("icon.", "").split(",")[0].strip()
    for k, v in ICON:
        if l == k:
            return v
    for k, v in ICON:
        if k in l:
            return v
    return ""


def fmt(v, pct):
    if v is None:
        return "?"
    if isinstance(v, list):
        return "/".join(fmt(x, pct) for x in v)
    return nf(v * 100) + " %" if pct else nf(v)


def attr_get(a, name):
    m = re.search(name + r'="([^"]+)"', a, re.I)
    return m.group(1) if m else None


def res(s, cv, attr, is_unit, col=None):
    if not s:
        return ""

    def curve(m):
        a = m.group(1)
        row = attr_get(a, "row")
        c = attr_get(a, "column")
        pct = 'format="percent"' in a
        st = 'type="stat"' in a
        v = cv_val(cv, row, int(c) if c is not None else col, is_unit)
        if v is None and st:
            return ""
        t = fmt(v, pct)
        if st:
            t = "+" + t + " " + icon_lbl(attr_get(a, "icon"))
        return t

    def attribute(m):
        a = m.group(1)
        v = (attr or {}).get(attr_get(a, "attributeID"))
        if not v:
            fb = attr_get(a, "fallbackRow")
            f = cv_val(cv, fb, None, is_unit) if fb else None
            return fmt(f, 'format="percent"' in a) if f is not None else "?"
        t = v[:3]
        return nf(t[0]) if len(set(t)) == 1 else "/".join(nf(x) for x in t)

    s = re.sub(r"<TFTCurveTable([^>]*)/>", curve, s)
    s = re.sub(r"<TFTAttribute([^>]*)/>", attribute, s)
    s = re.sub(r"\{[A-Za-z0-9_.]+\}", "", s)
    s = re.sub(r"<img[^>]*/>", "", s)
    s = s.replace("</>", "")
    s = re.sub(r"</?[A-Za-z][^>]*>", "", s).replace("\r", "")
    s = re.sub(r"\s*\([^()]*\?[^()]*\)", "", s)
    s = "\n".join(l for l in s.split("\n") if not re.search(r":\s*\?", l) and l.strip() != "?")
    s = s.replace(" ? ", " X ")
    s = re.sub(r"\n{3,}", "\n\n", s)
    s = re.sub(r"[ \t]+", " ", s).replace(" .", ".")
    return s.strip()


def p100(d):
    v = round(float("0." + d) * 1000) / 10
    return nf(v)


def fix_d(s):
    if not s:
        return s
    s = s.replace(" ", " ").replace(" ", " ")
    s = re.sub(r"\b0,(\d+) de dégâts en moins",
               lambda m: str(round((1 - float("0." + m.group(1))) * 100)) + " % de dégâts en moins", s)
    s = re.sub(r"\b1,(\d+) (de |d')?(PV max|dégâts d'attaque bonus|puissance supplémentaire|PV|"
               r"dégâts d'attaque|puissance|vitesse d'attaque bonus|vitesse d'attaque)",
               lambda m: p100(m.group(1)) + " % " + (m.group(2) or "de ") + m.group(3), s)
    s = re.sub(r"\b0,(\d+) (de |d'|des )", lambda m: p100(m.group(1)) + " % " + m.group(2), s)
    s = re.sub(r"\b0,(\d+)(?=\s*[,.;)]|\s*$| qui| en| sous| plus| supplémentaires| bonus)",
               lambda m: p100(m.group(1)) + " %", s)
    s = s.replace("? ", "").replace(" ?", " X")
    return re.sub(r" +", " ", s.replace(" ,", ",")).strip()


def fix_s(s):
    if not s:
        return s
    s = s.replace(" ", " ").replace(" ", " ")
    s = re.sub(r"\+1,(\d+) (vitesse d'attaque|amplification des dégâts)",
               lambda m: "+" + p100(m.group(1)) + " % " + m.group(2), s)
    s = re.sub(r"\+0,(\d+) (puissance|dégâts d'attaque)",
               lambda m: "+" + p100(m.group(1)) + " % " + m.group(2), s)
    s = re.sub(r"\+[0-9,]+(?= \+|$)", "", s).replace("?", "")
    return re.sub(r" +", " ", s).strip()


def build_td(L):
    U, T, I = {}, {}, {}
    for u in L.get("units", []):
        if not u.get("cost") or u["cost"] > 7 or not u.get("ability") or u.get("name") == "Golem":
            continue
        n = "Akali TD" if "TrueDamage" in u.get("apiName", "") else u["name"]
        ul = ""
        if u.get("unlock"):
            ul = u["unlock"].get("manual_conditions") or " ".join(
                c.get("text", "") for c in u["unlock"].get("conditions", []))
        U[n] = {"c": u["cost"], "t": u.get("traits", []), "an": u["ability"].get("name", ""),
                "ad": fix_d(res(u["ability"].get("desc"), u.get("curveValues"), u.get("attributeValues"), True)),
                "ul": fix_d(res(ul, {}, {}, False))}
    for t in L.get("traits", []):
        cv = t.get("curveValues")
        T[t["name"]] = {"d": fix_d(res(t.get("desc"), cv, {}, False, 1)),
                        "b": [[e["minUnits"], fix_d(res(e["desc"], cv, {}, False))]
                              for e in (t.get("effects") or []) if e.get("desc")],
                        "ty": t.get("type"), "k": (t.get("apiName") or "").lower()}
    for i in L.get("items", []):
        tg = i.get("tags") or []
        k = ("comp" if "Component" in tg else "radiant" if "Radiant" in tg else "artifact" if "Artifact" in tg
             else "emblem" if "Emblem" in tg else "craft" if "Item.Equippable.Item.Craftable" in tg
             else "support" if "Item.Equippable.Item.Support" in tg else None)
        if not k:
            continue
        I[i["name"]] = {"en": i.get("en_name"), "k": k,
                        "d": fix_d(res(i.get("desc"), i.get("curveValues"), {}, False)),
                        "s": fix_s(res(i.get("statLine"), i.get("curveValues"), {}, False))}
    return {"U": U, "T": T, "I": I}


# ---------------------------------------------------------------- compos
def guess_name(api):
    s = re.sub(r"^DA_(\d+_)?", "", api)
    s = re.sub(r"\d+(_.*)?$", "", s)
    return s


def build_comps(L, cdata, cstats, min_games=1500):
    unit_name = {u["apiName"]: ("Akali TD" if "TrueDamage" in u["apiName"] else u["name"])
                 for u in L.get("units", [])}
    trait_name = {t["apiName"]: t["name"] for t in L.get("traits", [])}
    item_name = {i["apiName"]: i["name"] for i in L.get("items", [])}
    aug_name = {a["apiName"]: a["name"] for a in L.get("augments", [])}

    def un(api):
        n = unit_name.get(api) or guess_name(api)
        return NAME_FIX.get(n, n)

    stats = {r["cluster"]: r["places"] for r in cstats.get("results", []) if r.get("cluster")}
    out = []
    for cid, c in cdata["results"]["data"]["cluster_details"].items():
        pl = stats.get(str(cid)) or stats.get(cid)
        if not pl or len(pl) < 9 or pl[8] < min_games:
            continue
        tot = pl[8]
        avg = sum((i + 1) * pl[i] for i in range(8)) / tot
        top4 = sum(pl[:4]) / tot * 100
        win = pl[0] / tot * 100
        units_api = [u.strip() for u in (c.get("units_string") or "").split(",") if u.strip()]
        units = [un(u) for u in units_api]
        parts, carry_api = [], None
        names = [x.strip() for x in (c.get("name_string") or "").split(",") if x.strip()] or \
            [p.get("name", "") for p in c.get("name") or []]
        for a in names:
            if a in unit_name or a in units_api:
                parts.append(un(a))
                if a in units_api:
                    carry_api = a
            elif a in trait_name:
                parts.append(trait_name[a])
            elif a in aug_name:
                parts.append(aug_name[a])
            else:
                parts.append(guess_name(a))
        builds = c.get("builds") or []
        build = next((b for b in builds if b.get("unit") == carry_api), None) if carry_api else None
        if not build and builds:
            build = builds[0]
            carry_api = build.get("unit")
        if not carry_api and units_api:
            carry_api = units_api[0]
        carry = un(carry_api) if carry_api else ""
        items = [item_name.get(x, guess_name(x)) for x in (build or {}).get("buildName", [])][:3]
        lev = c.get("levelling") or "Standard"
        m = re.match(r"lvl\s*(\d)", lev, re.I)
        style = "Reroll %s" % m.group(1) if m else lev
        d = c.get("difficulty") or 0
        diff = "Easy" if d < -0.1 else "Hard" if d > 0.15 else "Medium"
        if carry and carry in units:
            units = [carry] + [u for u in units if u != carry]
        out.append([" ".join(parts) or carry, style, diff, round(avg, 2), round(top4, 2), round(win, 2),
                    tot, carry, items, units])
    out.sort(key=lambda r: r[3])
    return out[:45]


def build_pos(L, positions):
    unit_name = {u["apiName"]: ("Akali TD" if "TrueDamage" in u["apiName"] else u["name"])
                 for u in L.get("units", [])}
    by = {}
    for p in positions.get("positions", []):
        n = unit_name.get(p["unit"])
        if not n:
            continue
        by.setdefault(n, {})[int(p["position"].replace("cell_", ""))] = p["count"]
    out = {}
    for n, cells in by.items():
        tot = sum(cells.values()) or 1
        lst = sorted(((c, round(k / tot, 3)) for c, k in cells.items()), key=lambda x: -x[1])
        out[n] = [[c, p] for c, p in lst if p >= 0.01][:8]
    return out


def build_aug(augs, trait_name, tier_list):
    """Augments : [nom, rarete (1/2/3), tier S-D, effet, types lies, icone, tags]."""
    tier = {}
    for label, ids in tier_list:
        for i in ids:
            tier.setdefault(i, label)
    rar = {"Silver": 1, "Gold": 2, "Prismatic": 3}
    out, seen = [], set()
    for a in augs:
        k = a.get("apiName") or a.get("k")
        n = a.get("name") or a.get("n")
        if not n or k not in tier or n in seen:
            continue
        seen.add(n)
        d = res(a.get("desc") or a.get("d") or "", a.get("curveValues") or a.get("cv") or {}, {}, False)
        d = re.sub(r"<[^>]+>", "", d).replace("\r", "").strip()
        d = fix_d(re.sub(r"\n{3,}", "\n\n", d))
        trs = [trait_name.get(t, t) for t in (a.get("associatedTraits") or a.get("t") or [])]
        out.append([n, rar.get(a.get("rarity") or a.get("r"), 2), tier[k], d, trs,
                    (a.get("icon") or a.get("i") or "").lower(), a.get("manual_tags") or a.get("tg") or []])
    order = "SABCD"
    out.sort(key=lambda x: (order.index(x[2]) if x[2] in order else 9, x[0]))
    return out


def build_trend(L_units, cdata, s1, s7):
    """Tendance par compo : place moyenne sur 24 h vs 7 jours (+ = monte)."""
    def stat(rows):
        return {str(c): pl for c, pl in rows if pl and len(pl) >= 9 and pl[8]}
    a, b = stat(s1), stat(s7)
    t1 = sum(p[8] for p in a.values()) or 1
    t7 = sum(p[8] for p in b.values()) or 1
    out = []
    for cid, c in cdata["results"]["data"]["cluster_details"].items():
        p1, p7 = a.get(str(cid)), b.get(str(cid))
        if not p1 or not p7 or p1[8] < 300:
            continue
        avg = lambda pl: sum((i + 1) * pl[i] for i in range(8)) / pl[8]
        units = [L_units(u.strip()) for u in (c.get("units_string") or "").split(",") if u.strip()]
        new = (p1[8] / t1) >= 1.8 * (p7[8] / t7)
        out.append([units, round(avg(p7) - avg(p1), 2), 1 if new else 0])
    return out


COMPONENTS = {"BF Glaive", "Arc courbe", "Baguette trop grosse", "Larme de la déesse", "Cotte de mailles",
              "Manteau de Négatron", "Ceinture du géant", "Gants d'entraînement", "Spatule", "Poêle à frire"}


def build_rec(L, uip):
    """Objets les plus joues par champion (MetaTFT)."""
    item_name = {i["apiName"]: i["name"] for i in L.get("items", [])}
    unit_name = {u["apiName"]: ("Akali TD" if "TrueDamage" in u["apiName"] else u["name"]) for u in L.get("units", [])}
    out = {}
    for api, v in (uip.get("units") or {}).items():
        n = unit_name.get(api)
        if not n:
            continue
        names = [item_name.get(x.get("itemName")) for x in v.get("items", [])]
        out[n] = [x for x in names if x and x not in COMPONENTS][:6]
    return out


# ---------------------------------------------------------------- point d'entree
def patch_str(p):
    if isinstance(p, dict):
        return "%s%s" % (p.get("patch", ""), p.get("b_patch_version", ""))
    return p or ""


def get_all(force=False):
    """Renvoie les donnees live (ou le cache si internet ne repond pas)."""
    try:
        if not force and os.path.exists(CACHE_FILE) and time.time() - os.path.getmtime(CACHE_FILE) < 3 * 3600:
            with open(CACHE_FILE, encoding="utf-8") as f:
                d = json.load(f)
            # cache d'une ancienne version (sans augments / tendances) : on retelecharge
            if all(d.get("td", {}).get(k) for k in ("A", "TR", "R", "P", "IT", "DU", "SP")):
                return d
    except Exception:
        pass
    try:
        L = fetch_json(LOOKUPS)
        cdata = fetch_json(COMPS)
        cstats = fetch_json(STATS)
        try:
            pos = build_pos(L, fetch_json(POSITIONS))
        except Exception:
            pos = {}
        td = build_td(L)
        td["P"] = pos
        try:
            td["R"] = build_rec(L, fetch_json(UNIT_ITEMS))
        except Exception:
            td["R"] = {}
        trait_name = {t["apiName"]: t["name"] for t in L.get("traits", [])}
        unit_name = {u["apiName"]: ("Akali TD" if "TrueDamage" in u["apiName"] else u["name"]) for u in L.get("units", [])}
        un2 = lambda api: NAME_FIX.get(unit_name.get(api) or guess_name(api), unit_name.get(api) or guess_name(api))
        try:
            tiers = fetch_json(AUG_TIERS)["content"]["content"]["tierList"]
            td["A"] = build_aug(L.get("augments", []), trait_name,
                                [[x["label"], [c["id"] for c in x["content"]]] for x in tiers])
        except Exception:
            td["A"] = []
        try:
            unit_name = {u["apiName"]: ("Akali TD" if "TrueDamage" in u["apiName"] else u["name"])
                         for u in L.get("units", [])}
            un = lambda api: NAME_FIX.get(unit_name.get(api) or guess_name(api), unit_name.get(api) or guess_name(api))
            def rows(days):
                j = fetch_json(STATS.replace("days=3", "days=%d" % days))
                return [[r["cluster"], r["places"]] for r in j.get("results", []) if r.get("cluster")]
            td["TR"] = build_trend(un, cdata, rows(1), rows(7))
        except Exception:
            td["TR"] = []
        try:
            im = fetch_json(ITEMS_MATCHES)
            games = sum(g.get("count", 0) for g in (im.get("games") or [])) or 1
            uip = fetch_json(UNIT_ITEMS)
            iu = {k: [v.get("avg"), v.get("pick"), [x.get("unit") for x in (v.get("units") or [])[:5]]]
                  for k, v in (uip.get("itemNames") or {}).items()}
            items = [{"a": i["apiName"], "n": i["name"], "t": i.get("tags") or [], "c": len(i.get("composition") or [])}
                     for i in L.get("items", [])]
            td["IT"] = build_items(items, im.get("results") or [], games, iu, un2)
        except Exception:
            td["IT"] = []
        try:
            du = fetch_json(DU_STATS)
            td["DU"] = build_du(un2, cdata, [[r.get("cluster"), r.get("places")] for r in du.get("results", []) if r.get("cluster")])
        except Exception:
            td["DU"] = []
        try:
            td["SP"] = build_spark(un2, cdata)
        except Exception:
            td["SP"] = []
        meta = L.get("_metadata", {})
        data = {"ok": True,
                "meta": {"set": "Set 19 · Prismatic Tour", "patch": patch_str(cstats.get("resolved_patch")) or meta.get("patch", ""),
                         "updated": time.strftime("%Y-%m-%d"), "source": "MetaTFT (Platine+, 3 jours)",
                         "comps": build_comps(L, cdata, cstats)},
                "td": td}
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return data
    except Exception as e:
        try:
            with open(CACHE_FILE, encoding="utf-8") as f:
                d = json.load(f)
                d["offline"] = True
                return d
        except Exception:
            return {"ok": False, "error": str(e)}


# ================================================================ API Riot (Mes parties)
RIOT_REGION = {"EUW1": "europe", "EUN1": "europe", "TR1": "europe", "RU": "europe", "ME1": "europe",
               "NA1": "americas", "BR1": "americas", "LA1": "americas", "LA2": "americas", "OC1": "sea",
               "KR": "asia", "JP1": "asia", "SG2": "sea", "TW2": "sea", "VN2": "sea"}
_LOOK = {}


def _lookups():
    if not _LOOK.get("L"):
        _LOOK["L"] = fetch_json(LOOKUPS)
    return _LOOK["L"]


def _riot(url, key):
    import urllib.error
    req = urllib.request.Request(url, headers={"X-Riot-Token": key.strip(), "User-Agent": "TFTCoach/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        msg = {400: "Riot ID mal écrit (format : Nom#TAG).",
               401: "Clé API manquante ou invalide.",
               403: "Clé API refusée : elle a sans doute expiré (une clé de développement dure 24 h). "
                    "Génère-en une nouvelle sur developer.riotgames.com.",
               404: "Introuvable : vérifie ton Riot ID et ta région.",
               429: "Trop de requêtes d'un coup : attends 2 minutes et réessaie."}.get(e.code)
        raise RuntimeError(msg or "Erreur Riot (%s)." % e.code)


def riot_import(key, riot_id, platform="EUW1", count=20):
    """Dernieres parties TFT du joueur : place, unites, augments, niveau."""
    import urllib.parse
    if not key or "#" not in (riot_id or ""):
        return {"ok": False, "error": "Renseigne ta clé API et ton Riot ID (Nom#TAG)."}
    try:
        reg = RIOT_REGION.get(platform, "europe")
        name, tag = riot_id.split("#", 1)
        try:
            acc = _riot("https://%s.api.riotgames.com/riot/account/v1/accounts/by-riot-id/%s/%s"
                        % (reg, urllib.parse.quote(name.strip()), urllib.parse.quote(tag.strip().lstrip("#"))), key)
        except Exception as e:
            if "Introuvable" in str(e):
                raise Exception("Compte « %s#%s » introuvable chez Riot. Vérifie le nom ET le tag : le tag est ce qui suit le # "
                                "sous ton pseudo dans le client Riot (ex. #EUW, #1234). Les majuscules ne comptent pas, "
                                "mais une lettre en trop ou en moins, si." % (name.strip(), tag.strip()))
            raise
        puuid = acc["puuid"]
        ids = _riot("https://%s.api.riotgames.com/tft/match/v1/matches/by-puuid/%s/ids?count=%d"
                    % (reg, puuid, max(1, min(int(count), 40))), key)
        try:
            L = _lookups()
            un = {u["apiName"]: ("Akali TD" if "TrueDamage" in u["apiName"] else u["name"]) for u in L.get("units", [])}
            an = {a["apiName"]: a["name"] for a in L.get("augments", [])}
            inm = {i["apiName"]: i["name"] for i in L.get("items", [])}
        except Exception:
            un, an, inm = {}, {}, {}
        games = []
        for mid in ids:
            m = _riot("https://%s.api.riotgames.com/tft/match/v1/matches/%s" % (reg, mid), key)
            info = m.get("info", {})
            me = next((p for p in info.get("participants", []) if p.get("puuid") == puuid), None)
            if not me:
                continue
            mode = info.get("tft_game_type") or "standard"
            units = []
            for u in me.get("units", []):
                n = un.get(u.get("character_id")) or guess_name(u.get("character_id", ""))
                its = [inm.get(x) or guess_name(x) for x in (u.get("itemNames") or [])]
                units.append([NAME_FIX.get(n, n), u.get("tier", 1), its])
            games.append({"id": mid, "t": int(info.get("game_datetime") or 0), "p": int(me.get("placement") or 8),
                          "mode": mode, "queue": info.get("queue_id"), "lvl": me.get("level"),
                          "units": units, "aug": [an.get(a, guess_name(a)) for a in me.get("augments", [])],
                          "gold": me.get("gold_left"), "round": me.get("last_round"),
                          "traits": [[t.get("name"), t.get("num_units"), t.get("tier_current")] for t in me.get("traits", [])]})
            time.sleep(0.06)
        return {"ok": True, "games": games, "name": acc.get("gameName", name)}
    except Exception as e:
        return {"ok": False, "error": str(e) or "Connexion impossible."}


# ================================================================ mises a jour (GitHub)
UPDATE_BASE = "https://raw.githubusercontent.com/BRFWasim/tftcoach/HEAD/"
UPDATABLE = ("app/", "tftlive.py", "LISEZMOI.txt", "main.py", "build.bat", "creer_raccourci.bat",
             "lancer_sans_exe.bat", "icon.ico")


def app_root():
    import sys
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def local_version():
    try:
        with open(os.path.join(app_root(), "version.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"version": "0"}


def _sha(path):
    import hashlib
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(65536), b""):
                h.update(b)
        return h.hexdigest()
    except Exception:
        return ""


def _get(url, timeout=30):
    req = urllib.request.Request(url + ("&" if "?" in url else "?") + "t=%d" % time.time(),
                                 headers={"User-Agent": "TFTCoach/1.0", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check_update():
    loc = local_version().get("version", "0")
    try:
        rem = json.loads(_get(UPDATE_BASE + "version.json").decode("utf-8"))
    except Exception:
        return {"local": loc, "available": False, "error": "Impossible de joindre GitHub (pas d'internet ?)."}
    rv = str(rem.get("version", "0"))
    return {"local": loc, "remote": rv, "available": _vkey(rv) > _vkey(loc), "notes": rem.get("notes", "")}


def _vkey(v):
    # compare 2026.12.07.10 > 2026.12.07.9 (nombres, pas texte)
    return [int(x) if x.isdigit() else 0 for x in re.split(r"[.\-]", str(v))]


def do_update():
    import urllib.parse
    try:
        raw = _get(UPDATE_BASE + "version.json")
        rem = json.loads(raw.decode("utf-8"))
        root, n = app_root(), 0
        for rel, sha in (rem.get("files") or {}).items():
            rel = rel.replace("\\", "/")
            if rel.startswith("/") or ".." in rel or not rel.startswith(UPDATABLE):
                continue
            dest = os.path.join(root, *rel.split("/"))
            if _sha(dest) == sha:
                continue
            data = _get(UPDATE_BASE + urllib.parse.quote(rel))
            import hashlib
            if hashlib.sha256(data).hexdigest() != sha:
                return {"ok": False, "error": "Fichier abîmé pendant le téléchargement (%s). Réessaie." % rel}
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".new"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, dest)
            n += 1
        with open(os.path.join(root, "version.json"), "wb") as f:
            f.write(raw)
        try:
            os.remove(CACHE_FILE)
        except Exception:
            pass
        return {"ok": True, "n": n, "version": rem.get("version")}
    except Exception as e:
        return {"ok": False, "error": "Mise à jour impossible : %s" % e}


# ================================================================ fenetres (.exe)
def clear_web_cache(storage):
    """Vide le cache des pages (pas tes donnees) : l'appli relit toujours la derniere version des fichiers."""
    import shutil
    for root, dirs, _files in os.walk(storage):
        for d in list(dirs):
            if d in ("Cache", "Code Cache", "GPUCache", "Service Worker", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache"):
                try:
                    shutil.rmtree(os.path.join(root, d), ignore_errors=True)
                except Exception:
                    pass
                dirs.remove(d)


def run(webview, index_path):
    """Lance l'appli : fenetre principale + overlay en jeu (Ctrl+Maj+O)."""
    import threading
    import webbrowser
    state = {"ov": None, "shown": False}

    class Api:
        def whoami(self):
            return "main"

        def get_live(self):
            return get_all()

        def refresh(self):
            return get_all(force=True)

        def riot_import(self, key, riot_id, platform="EUW1", count=20):
            return riot_import(key, riot_id, platform, count)

        def open_url(self, url):
            if str(url).startswith("https://"):
                webbrowser.open(url)
            return True

        def toggle_overlay(self):
            toggle()
            return state["shown"]

        def get_details(self):
            return get_details()

        def check_update(self):
            return check_update()

        def do_update(self):
            return do_update()

        def restart(self):
            import subprocess
            import sys
            try:
                args = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.join(app_root(), "main.py")]
                subprocess.Popen(args, cwd=app_root())
            finally:
                os._exit(0)

    class OvApi(Api):
        def whoami(self):
            return "overlay"

        def ov_mini(self, mini):
            ov = state["ov"]
            if ov is not None:
                try:
                    ov.resize(400, 470 if mini else 760)
                except Exception:
                    pass
            return True

        def ov_opacity(self, a):
            # vraie transparence de la fenetre (Windows)
            try:
                import ctypes
                u = ctypes.windll.user32
                hwnd = u.FindWindowW(None, "TFT Coach · overlay")
                if hwnd:
                    st = u.GetWindowLongW(hwnd, -20)
                    u.SetWindowLongW(hwnd, -20, st | 0x80000)
                    u.SetLayeredWindowAttributes(hwnd, 0, max(60, min(255, int(float(a) * 255))), 2)
            except Exception:
                pass
            return True

    def toggle():
        ov = state["ov"]
        if ov is None:
            w = webview.create_window("TFT Coach · overlay", url=index_path, js_api=OvApi(), width=400, height=720,
                                      x=40, y=80, on_top=True, resizable=True, background_color="#12141c")

            def closed():
                state["ov"] = None
                state["shown"] = False
            try:
                w.events.closed += closed
            except Exception:
                pass
            state["ov"], state["shown"] = w, True
        elif state["shown"]:
            ov.hide()
            state["shown"] = False
        else:
            ov.show()
            state["shown"] = True

    def hotkey():
        # raccourci global Windows : Ctrl + Maj + O (meme pendant la partie)
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            if not user32.RegisterHotKey(None, 1, 0x0002 | 0x0004 | 0x4000, ord("O")):
                return
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
                if msg.message == 0x0312:
                    try:
                        toggle()
                    except Exception:
                        pass
        except Exception:
            pass

    storage = os.path.join(CACHE_DIR, "webview")
    os.makedirs(storage, exist_ok=True)
    clear_web_cache(storage)
    webview.create_window("TFT Coach", url=index_path, js_api=Api(), width=1440, height=920,
                          min_size=(1000, 680), background_color="#12141c")
    if os.name == "nt":
        threading.Thread(target=hotkey, daemon=True).start()
    # private_mode=False + storage_path : tes parties et boards restent sauvegardes
    webview.start(private_mode=False, storage_path=storage, http_server=True)


# ================================================================ details par compo (debut de partie, niveaux, placement)
DETAILS = "https://api-hc.metatft.com/tft-comps-api/comp_details?comp=%s&cluster_id=%s"
DETAILS_FILE = os.path.join(CACHE_DIR, "details_cache.json")


def _split(s):
    return [x.strip() for x in re.split(r"[&,]", s or "") if x.strip()]


def compact_detail(R, k, cdc):
    """Resume d'une compo MetaTFT (noms d'API) : boards par niveau, timings, placement, augments."""
    e, f, lv, p = {}, {}, {}, {}
    for lvl, arr in (R.get("early_options") or {}).items():
        if arr:
            b = max(arr, key=lambda x: x.get("count", 0))
            e[lvl] = [_split(b.get("unit_list")), round(b.get("win") or 0, 3), b.get("count", 0)]
    for lvl, arr in (R.get("options") or {}).items():
        if arr:
            b = max(arr, key=lambda x: x.get("score", 0))
            if b.get("count", 0) >= 50:
                f[lvl] = [_split(b.get("units_list")), 0, b.get("count", 0)]
    for x in R.get("levels") or []:
        if x.get("stage"):
            lv[str(x["level"])] = "%s-%s" % (x["stage"], x["round"])
    for u, o in ((R.get("positioning") or {}).get("units") or {}).items():
        pos = o.get("positions") or []
        if pos:
            p[u] = int(str(pos[0]["cell"]).replace("cell_", ""))
    a = [x["aug"] for x in sorted(R.get("augments") or [], key=lambda x: -x.get("pcnt", 0))[:6]]
    return {"k": k, "u": _split(cdc.get("units_string")), "st": cdc.get("stars") or [], "e": e, "f": f, "lv": lv, "p": p, "a": a}


def build_details(det, unit_name, aug_name):
    """Convertit les noms d'API en noms affiches par l'appli."""
    def un(api):
        n = unit_name(api) or ""
        n = re.sub(r"^\d+Star", "", n).split("_")[0]
        if n.startswith(("Seraphine", "Séraphine")):
            n = "Seraphine"
        return NAME_FIX.get(n, n)
    out = []
    for d in det:
        out.append({"u": [un(x) for x in d["u"]], "st": [un(x) for x in d["st"]],
                    "e": {l: [[un(x) for x in v[0]], v[1]] for l, v in d["e"].items()},
                    "f": {l: [un(x) for x in v[0]] for l, v in d["f"].items()},
                    "lv": d["lv"], "p": {un(u): c for u, c in d["p"].items()},
                    "a": [aug_name.get(x, x) for x in d["a"]]})
    return out


def get_details(force=False):
    """Details de toutes les compos (telecharge en parallele, cache 12 h)."""
    try:
        if not force and os.path.exists(DETAILS_FILE) and time.time() - os.path.getmtime(DETAILS_FILE) < 12 * 3600:
            with open(DETAILS_FILE, encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    try:
        from concurrent.futures import ThreadPoolExecutor
        L = _lookups()
        names = {u["apiName"]: ("Akali TD" if "TrueDamage" in u["apiName"] else u["name"]) for u in L.get("units", [])}
        unit_name = lambda api: NAME_FIX.get(names.get(api) or guess_name(api), names.get(api) or guess_name(api))
        aug_name = {a["apiName"]: a["name"] for a in L.get("augments", [])}
        cdata = fetch_json(COMPS)
        cid = cdata["results"]["data"].get("cluster_id")
        cds = cdata["results"]["data"]["cluster_details"]
        ids = [k for k, c in cds.items() if (c.get("overall") or {}).get("count", 0) >= 1500]

        def one(k):
            try:
                return compact_detail(fetch_json(DETAILS % (k, cid), timeout=30)["results"], k, cds[k])
            except Exception:
                return None
        with ThreadPoolExecutor(max_workers=8) as ex:
            det = [d for d in ex.map(one, ids) if d]
        data = {"ok": True, "D": build_details(det, unit_name, aug_name)}
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(DETAILS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return data
    except Exception as e:
        try:
            with open(DETAILS_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"ok": False, "error": str(e)}


# ================================================================ tier list des objets + stats Double Up
ITEMS_MATCHES = ("https://api-hc.metatft.com/tft-stat-api/items_matches?queue=1100&patch=current&days=3"
                 "&rank=CHALLENGER,DIAMOND,EMERALD,GRANDMASTER,MASTER,PLATINUM&permit_filter_adjustment=true")
DU_STATS = ("https://api-hc.metatft.com/tft-comps-api/comps_stats?queue=1160&patch=current&days=3"
            "&rank=CHALLENGER,DIAMOND,EMERALD,GRANDMASTER,MASTER,PLATINUM&permit_filter_adjustment=true")


def item_cat(a, tags, comp_len, name):
    tg = " ".join(tags or [])
    if "Emblem" in a or (name or "").startswith("Emblème"):
        return "emblem"
    if "Radiant" in a or "Radiant" in tg:
        return "radiant"
    if "Artifact" in a or "Artifact" in tg:
        return "artifact"
    if comp_len == 2:
        return "craft"
    return None


def build_items(items, im_rows, games, item_units, unit_name):
    """[nom, categorie, place moy., % de parties, meilleurs porteurs, icone]"""
    info = {i["a"]: i for i in items}
    out = []
    for r in im_rows:
        a, pl = r.get("itemName"), r.get("places") or []
        i = info.get(a)
        n = sum(pl)
        if not i or n < 300:
            continue
        cat = item_cat(a, i.get("t"), i.get("c", 0), i.get("n"))
        if not cat:
            continue
        avg = sum((k + 1) * v for k, v in enumerate(pl)) / n
        us = [unit_name(u) for u in (item_units.get(a) or [None, None, []])[2]][:4]
        out.append([i["n"], cat, round(avg, 2), round(100.0 * n / max(1, games), 2), us, a.lower()])
    out.sort(key=lambda x: x[2])
    return out


def build_du(unit_name, cdata, rows):
    """Stats Double Up par compo : [unites, place d'equipe moy. (1-4), top 2 %, victoire %, parties]"""
    cds = cdata["results"]["data"]["cluster_details"]
    out = []
    for cid, pl in rows:
        c = cds.get(str(cid))
        if not c or not pl or len(pl) < 8:
            continue
        n = sum(pl[:8])
        if n < 300:
            continue
        team = sum(((k // 2) + 1) * pl[k] for k in range(8)) / n
        out.append([[unit_name(u.strip()) for u in (c.get("units_string") or "").split(",") if u.strip()],
                    round(team, 2), round(100.0 * sum(pl[:4]) / n, 1), round(100.0 * sum(pl[:2]) / n, 1), n])
    return out


def build_spark(unit_name, cdata):
    """Place moyenne jour par jour (7 jours) : [unites, [[jour, place], ...]]"""
    out = []
    for c in cdata["results"]["data"]["cluster_details"].values():
        if (c.get("overall") or {}).get("count", 0) < 1500:
            continue
        pts = [[t["day"][5:10], round(t["avg"], 3)] for t in (c.get("trends") or []) if t.get("count", 0) >= 100]
        if len(pts) >= 3:
            out.append([[unit_name(u.strip()) for u in (c.get("units_string") or "").split(",") if u.strip()], pts])
    return out
