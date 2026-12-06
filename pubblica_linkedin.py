"""Pubblica su LinkedIn (Pagina aziendale) i post del Calendario Notion arrivati all'orario.
Gira su GitHub Actions ogni 10 minuti. Le chiavi arrivano dalle variabili d'ambiente (GitHub Secrets).
Pubblica un post solo se: Testo approvato + Immagine approvata, data/ora passata da non più di FINESTRA_ORE,
casella "Pubblicato su LinkedIn" vuota. Poi spunta la casella. Con DRY_RUN=1 non pubblica nulla."""
import datetime as dt, json, os, re, sys, urllib.error, urllib.parse, urllib.request

FINESTRA_ORE = 3
CALENDARIO = "09866153-f949-463b-bbc2-7cedbf63d773"
E = os.environ
DRY = E.get("DRY_RUN") == "1"
VER = E.get("LINKEDIN_API_VERSION", "202610")


def http(method, url, headers=None, data=None, timeout=90):
    req = urllib.request.Request(url, method=method, headers=headers or {}, data=data)
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {url.split('?')[0]} -> {e.code}: {e.read().decode()[:300]}")


def notion(method, path, body=None):
    r = http(method, "https://api.notion.com/v1/" + path,
             {"Authorization": "Bearer " + E["NOTION_TOKEN"], "Notion-Version": "2025-09-03", "Content-Type": "application/json"},
             json.dumps(body).encode() if body is not None else None)
    return json.load(r)


def testo(p):
    return "".join(x["plain_text"] for x in p[p["type"]])


def escape_li(s):
    """LinkedIn tronca il testo se trova questi caratteri senza protezione."""
    return re.sub(r'([\\|{}@\[\]()<>#*_~])', r"\\\1", s)


def token_linkedin():
    dati = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": E["LINKEDIN_REFRESH_TOKEN"],
                                   "client_id": E["LINKEDIN_CLIENT_ID"], "client_secret": E["LINKEDIN_CLIENT_SECRET"]}).encode()
    r = http("POST", "https://www.linkedin.com/oauth/v2/accessToken", {"Content-Type": "application/x-www-form-urlencoded"}, dati)
    return json.load(r)["access_token"]


def intest(tok, json_body=False):
    h = {"Authorization": "Bearer " + tok, "LinkedIn-Version": VER, "X-Restli-Protocol-Version": "2.0.0"}
    if json_body: h["Content-Type"] = "application/json"
    return h


def carica_immagine(tok, dati):
    r = json.load(http("POST", "https://api.linkedin.com/rest/images?action=initializeUpload", intest(tok, True),
                       json.dumps({"initializeUploadRequest": {"owner": E["LINKEDIN_ORG_URN"]}}).encode()))["value"]
    http("PUT", r["uploadUrl"], {"Authorization": "Bearer " + tok, "Content-Type": "application/octet-stream"}, dati, 180)
    return r["image"]


def pubblica(tok, commento, immagine_urn):
    body = {"author": E["LINKEDIN_ORG_URN"], "commentary": escape_li(commento), "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
            "content": {"media": {"id": immagine_urn, "altText": "Immagine del post"}},
            "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}
    r = http("POST", "https://api.linkedin.com/rest/posts", intest(tok, True), json.dumps(body).encode())
    return r.headers.get("x-restli-id")


def main():
    ora = dt.datetime.now(dt.timezone.utc)
    da = ora - dt.timedelta(hours=FINESTRA_ORE)
    filtro = {"and": [
        {"property": "Testo approvato", "checkbox": {"equals": True}},
        {"property": "Immagine approvata", "checkbox": {"equals": True}},
        {"property": "Pubblicato su LinkedIn", "checkbox": {"equals": False}},
        {"property": "Data Pubblicazione", "date": {"on_or_after": da.date().isoformat()}},
        {"property": "Data Pubblicazione", "date": {"on_or_before": ora.date().isoformat()}}]}
    righe = notion("POST", f"data_sources/{CALENDARIO}/query", {"filter": filtro, "page_size": 50})["results"]
    dovuti = []
    for r in righe:
        d = r["properties"]["Data Pubblicazione"]["date"]
        if not d: continue
        s = d["start"]
        if "T" not in s: continue  # senza orario non si può sapere quando
        quando = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if da <= quando <= ora:
            dovuti.append((quando, r))
    dovuti.sort(key=lambda x: x[0])
    print(f"{len(dovuti)} post da pubblicare su LinkedIn ora ({ora.isoformat(timespec='minutes')})")
    if not dovuti: return
    tok = None if DRY else token_linkedin()
    for quando, r in dovuti:
        p = r["properties"]
        titolo = f"post del {quando:%d/%m %H:%M} (riga {r['id'][:8]})"  # mai il titolo vero nei log: il repository è pubblico
        corpo = testo(p["Testo Post"]).strip()
        files = p["Immagine Scelta"]["files"]
        if not corpo or not files:
            print("SALTATO (manca testo o immagine):", titolo); continue
        if re.search(r"\(\s*max\b", corpo, re.IGNORECASE):  # nota di Max rimasta nel testo: non si pubblica
            print("SALTATO (nel testo c'è una nota di Max tra parentesi, da applicare e togliere):", titolo); continue
        if DRY:
            print("DRY_RUN, pubblicherei:", titolo, "|", quando.isoformat(), "|", len(corpo), "caratteri"); continue
        f = files[0]
        img = http("GET", (f.get("file") or f.get("external"))["url"]).read()
        try:
            urn = pubblica(tok, corpo, carica_immagine(tok, img))
        except Exception as e:
            print("ERRORE su", titolo, ":", e); sys.exit(1)
        notion("PATCH", "pages/" + r["id"], {"properties": {"Pubblicato su LinkedIn": {"checkbox": True}}})
        print("Pubblicato:", titolo, urn)


main()
